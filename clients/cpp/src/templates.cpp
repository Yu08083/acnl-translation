#include "acnl/dictionary.hpp"
#include "budget.hpp"
#include "text.hpp"

#include <algorithm>
#include <charconv>
#include <cstring>

namespace acnl {
namespace {

constexpr std::size_t max_capture_bytes = 512;

struct Pattern {
    std::array<std::string_view, 4> names;
    std::array<std::string_view, 5> literals;
    std::size_t slots = 0;
};

bool parse_pattern(std::string_view source, Pattern& pattern) {
    for (;;) {
        const auto start = source.find('{');
        pattern.literals[pattern.slots] = source.substr(0, start);
        if (start == source.npos) return pattern.slots != 0;
        const auto end = source.find('}', start + 1);
        if (end == source.npos || end - start < 2 || pattern.slots == pattern.names.size()) return false;
        pattern.names[pattern.slots++] = source.substr(start + 1, end - start - 1);
        source.remove_prefix(end + 1);
    }
}

bool numbered_slot(std::uint32_t slots, std::size_t index) {
    const auto type = (slots >> (index * 8)) & 0xFF;
    return type == 1 + static_cast<unsigned>(SlotType::Number) || type == 1 + static_cast<unsigned>(SlotType::Quantity) ||
        type == 1 + static_cast<unsigned>(SlotType::Money) || type == 1 + static_cast<unsigned>(SlotType::QuantityPlural);
}

bool numeric_byte(char byte) {
    return (byte >= '0' && byte <= '9') || byte == ',' || byte == '.';
}

bool marked_question(std::string_view text) {
    const auto last = text.find_last_not_of(" \t\r\n");
    if (last == text.npos) return false;
    if (text[last] == '?') return true;
    return last >= 2 && text.substr(last - 2, 3) == u8"？";
}

std::size_t adjacent_boundary(std::string_view input, const Pattern& pattern, std::uint32_t slots, std::size_t index) {
    const bool first_numeric = numbered_slot(slots, index), second_numeric = numbered_slot(slots, index + 1);
    if (first_numeric == second_numeric) return input.npos;
    if (first_numeric) {
        const auto stop = std::find_if_not(input.begin(), input.end(), numeric_byte);
        return stop != input.end() ? static_cast<std::size_t>(stop - input.begin()) : input.npos;
    }
    const auto delimiter = pattern.literals[index + 2];
    auto stop = input.npos;
    if (index + 2 == pattern.slots) {
        if (input.size() <= delimiter.size() || input.substr(input.size() - delimiter.size()) != delimiter) return input.npos;
        stop = input.size() - delimiter.size();
    } else if (!delimiter.empty()) {
        stop = input.find(delimiter, 1);
    }
    if (stop == input.npos || !stop || !numeric_byte(input[stop - 1])) return input.npos;
    while (stop > 0 && numeric_byte(input[stop - 1])) --stop;
    return stop;
}

bool capture(std::string_view input, const Pattern& pattern, std::uint32_t slots, std::array<std::string_view, 4>& values, unsigned attempts) {
    if (input.substr(0, pattern.literals.front().size()) != pattern.literals.front()) return false;
    input.remove_prefix(pattern.literals.front().size());
    for (std::size_t index = 0; index < pattern.slots; ++index) {
        const auto literal = pattern.literals[index + 1];
        std::size_t stop = 0;
        if (index + 1 == pattern.slots) {
            if (input.size() <= literal.size() || input.substr(input.size() - literal.size()) != literal) return false;
            stop = input.size() - literal.size();
        } else if (literal.empty()) {
            if (attempts & 3) return false;
            stop = adjacent_boundary(input, pattern, slots, index);
            attempts >>= 2;
        } else {
            stop = input.find(literal, 1);
            for (unsigned position = 0; position < (attempts & 3) && stop != input.npos; ++position) stop = input.find(literal, stop + 1);
            attempts >>= 2;
        }
        if (stop == input.npos || !stop || stop > max_capture_bytes || input.substr(0, stop).find_first_of("\n\r") != input.npos) return false;
        values[index] = input.substr(0, stop);
        input.remove_prefix(stop + literal.size());
    }
    return input.empty();
}

bool decimal(std::string_view value, std::size_t maximum) {
    return !value.empty() && value.size() <= maximum && std::all_of(value.begin(), value.end(), [](char digit) {
        return digit >= '0' && digit <= '9';
    });
}

bool unsigned_value(std::string_view value, unsigned minimum, unsigned maximum) {
    if (!decimal(value, 2)) return false;
    unsigned number = 0;
    std::from_chars(value.data(), value.data() + value.size(), number);
    return number >= minimum && number <= maximum;
}

bool numeric(std::string_view value, SlotType type) {
    if (type == SlotType::QuantityPlural) {
        if (!decimal(value, 6)) return false;
        unsigned quantity = 0;
        std::from_chars(value.data(), value.data() + value.size(), quantity);
        return quantity >= 2;
    }
    if (type == SlotType::Time) {
        const auto colon = value.find(':');
        if (colon == value.npos) return unsigned_value(value, 0, 23);
        return value.size() - colon == 3 && unsigned_value(value.substr(0, colon), 0, 23) &&
            unsigned_value(value.substr(colon + 1), 0, 59);
    }
    if (type == SlotType::Date) {
        return value.size() == 10 && value[4] == '-' && value[7] == '-' && decimal(value.substr(0, 4), 4) &&
            unsigned_value(value.substr(5, 2), 1, 12) && unsigned_value(value.substr(8), 1, 31);
    }
    if (type != SlotType::Quantity && type != SlotType::Number && type != SlotType::Money) return false;
    const auto dot = value.find('.');
    if (dot != value.npos && !decimal(value.substr(dot + 1), 3)) return false;
    value = value.substr(0, dot);
    auto comma = value.find(',');
    if (comma == value.npos) return decimal(value, 12);
    if (!decimal(value.substr(0, comma), 3)) return false;
    for (unsigned groups = 0; comma != value.npos; ++groups) {
        if (groups > 2) return false;
        value.remove_prefix(comma + 1);
        comma = value.find(',');
        const auto group = value.substr(0, comma);
        if (group.size() != 3 || !decimal(group, 3)) return false;
    }
    return true;
}

std::uint32_t slot_mask(SlotType type) {
    const auto bit = 1U << static_cast<unsigned>(type);
    if (type == SlotType::Work) return bit | slot_mask(SlotType::Anime) | slot_mask(SlotType::Manga) | slot_mask(SlotType::LightNovel) |
        slot_mask(SlotType::Game) | slot_mask(SlotType::Song) | slot_mask(SlotType::Film);
    if (type == SlotType::Person) return bit | slot_mask(SlotType::Player) | slot_mask(SlotType::Npc) |
        slot_mask(SlotType::Character) | slot_mask(SlotType::Artist);
    if (type != SlotType::Name) return bit;
    return bit | slot_mask(SlotType::Person) | slot_mask(SlotType::Town) | slot_mask(SlotType::Resident);
}

bool work_slot(SlotType type) {
    return (slot_mask(SlotType::Work) & (1U << static_cast<unsigned>(type))) != 0;
}

bool fallback_available(Dictionary& dictionary, const Options& options) {
    return options.fallback && options.fallback != &dictionary && !dictionary.source_language().empty() &&
        options.fallback->source_language() == dictionary.source_language() && options.fallback->version() == dictionary.version();
}

bool append(char* output, std::size_t capacity, std::size_t& size, std::string_view value) {
    if (value.size() >= capacity - size) return false;
    if (!value.empty()) std::memcpy(output + size, value.data(), value.size());
    size += value.size();
    output[size] = '\0';
    return true;
}

bool render(std::string_view format, const Pattern& pattern, const std::array<std::string_view, 4>& values,
            char* output, std::size_t capacity, std::size_t& size) {
    size = 0;
    for (;;) {
        const auto start = format.find('{');
        if (!append(output, capacity, size, format.substr(0, start))) return false;
        if (start == format.npos) return true;
        const auto end = format.find('}', start + 1);
        if (end == format.npos) return false;
        const auto key = format.substr(start + 1, end - start - 1);
        const auto* name = std::find(pattern.names.data(), pattern.names.data() + pattern.slots, key);
        if (name == pattern.names.data() + pattern.slots || !append(output, capacity, size, values[name - pattern.names.data()])) return false;
        format.remove_prefix(end + 1);
    }
}

std::size_t separator(std::string_view input, std::size_t cursor, bool strong) {
    const char byte = input[cursor];
    if (strong) {
        if (byte == '\n' || byte == '\r' || byte == '!' || byte == '?') return 1;
        const auto sequence = input.substr(cursor, 3);
        if (sequence == u8"。" || sequence == u8"！" || sequence == u8"？") return 3;
    } else {
        if (byte == ' ' || byte == '\t') return 1;
        if (input.substr(cursor, 3) == u8"　") return 3;
    }
    return 0;
}

}

Status Dictionary::templates(std::string_view input, char* output, std::size_t capacity, const Options& options, unsigned depth) {
    if (!templates_ || input.empty() || input.size() > 256 || depth > options.limits.max_depth) return Status::Unchanged;
    const bool kana = source_language() == "ja";
    std::array<char, max_capture_bytes + 1> normalized;
    const auto normalization = normalize(input, normalized.data(), normalized.size(), kana);
    if (normalization.status != Status::Translated) return Status::Unchanged;

    const bool question = marked_question(input);
    std::array<char, max_text_bytes + 1> buffer, candidate;
    for (const bool use_normalized : {false, true}) {
        const auto matching = use_normalized ? std::string_view(normalized.data(), normalization.size) : input;
        for (std::uint32_t index = 0; index < templates_; ++index) {
            Template rule;
            if (!read_template(index, rule)) return Status::InvalidDictionary;
            std::string_view source;
            if (!options.category.empty()) {
                if (!read_text(rule.category, buffer.data(), buffer.size(), source)) return Status::InvalidDictionary;
                if (source != options.category) continue;
            }
            if (!use_normalized || question) {
                if (!read_text(rule.raw, buffer.data(), buffer.size(), source)) return Status::InvalidDictionary;
                if (question && !marked_question(source)) continue;
            }
            if (use_normalized && !read_text(rule.normalized, buffer.data(), buffer.size(), source)) return Status::InvalidDictionary;
            Pattern pattern{};
            std::array<std::string_view, 4> captured;
            if (!parse_pattern(source, pattern) || !capture(matching, pattern, rule.slots, captured, 0)) continue;

            const auto attempts = 1U << (2 * (pattern.slots - 1));
            for (unsigned attempt = 0; attempt < attempts; ++attempt) {
                if (!spend_budget(0)) return Status::BudgetExceeded;
                if (attempt && !capture(matching, pattern, rule.slots, captured, attempt)) continue;
                std::array<std::array<char, max_capture_bytes + 1>, 4> slot_buffers;
                std::array<std::string_view, 4> values;
                std::array<char, max_text_bytes + 1> series;
                std::string_view scope = options.series;
                bool all_resolved = true;
                for (std::size_t step = 0; step < pattern.slots * 2; ++step) {
                    const auto slot = step % pattern.slots;
                    const auto encoded = (rule.slots >> (slot * 8)) & 0xFF;
                    if (!encoded) return Status::InvalidDictionary;
                    const auto type = static_cast<SlotType>(encoded - 1);
                    const bool work = work_slot(type);
                    if (work != (step < pattern.slots)) continue;
                    auto& destination = slot_buffers[slot];
                    const auto folded = normalize(captured[slot], destination.data(), destination.size(), kana);
                    if (folded.status != Status::Translated || !folded.size) {
                        all_resolved = false;
                        break;
                    }
                    const std::string_view key(destination.data(), folded.size);
                    if (numeric(key, type)) {
                        values[slot] = key;
                        continue;
                    }
                    if (type == SlotType::QuantityPlural) {
                        all_resolved = false;
                        break;
                    }
                    bool supplied = false;
                    std::array<char, max_capture_bytes + 1> entity_key;
                    for (std::size_t entity = 0; options.entities && entity < options.entity_count; ++entity) {
                        if (!spend_budget(0)) return Status::BudgetExceeded;
                        const auto& item = options.entities[entity];
                        if (static_cast<unsigned>(item.type) > static_cast<unsigned>(SlotType::QuantityPlural) || !(slot_mask(type) & (1U << static_cast<unsigned>(item.type)))) continue;
                        const auto folded_entity = normalize(item.source, entity_key.data(), entity_key.size(), kana);
                        const auto target = item.target.empty() ? item.source : item.target;
                        if (folded_entity.status == Status::Translated && key == std::string_view(entity_key.data(), folded_entity.size) &&
                            target.size() <= max_capture_bytes && text::units(target) != std::size_t(-1)) {
                            values[slot] = target;
                            if (work && !item.series.empty()) scope = item.series;
                            supplied = true;
                            break;
                        }
                    }
                    if (supplied) continue;
                    if (depth >= options.limits.max_depth) {
                        all_resolved = false;
                        break;
                    }
                    auto settings = options;
                    settings.mode = Mode::Standard;
                    settings.category = {};
                    if (type == SlotType::Character) settings.series = scope;
                    settings.slot_types = slot_mask(type);
                    settings.max_utf16_units = 0;
                    auto* link = work ? series.data() : nullptr;
                    auto result = lookup(captured[slot], destination.data(), destination.size(), settings, link, series.size());
                    if (result == Status::Unchanged && fallback_available(*this, settings)) {
                        result = settings.fallback->lookup(captured[slot], destination.data(), destination.size(), settings, link, series.size());
                    }
                    if (result == Status::InvalidDictionary) return result;
                    if (result != Status::Translated) {
                        all_resolved = false;
                        break;
                    }
                    values[slot] = destination.data();
                    if (work && series[0]) scope = series.data();
                }
                if (!all_resolved) continue;

                const auto preferred = std::min(4U, static_cast<unsigned>(options.mode));
                std::array<char, max_text_bytes + 1> format;
                for (const auto mode : text::mode_sequence[preferred]) {
                    if (!rule.modes[mode]) continue;
                    std::string_view rendering;
                    if (!read_text(rule.modes[mode], format.data(), format.size(), rendering)) return Status::InvalidDictionary;
                    std::size_t size = 0;
                    if (!render(rendering, pattern, values, candidate.data(), candidate.size(), size) || !size) continue;
                    const std::string_view result(candidate.data(), size);
                    if (!options.max_utf16_units || text::units(result) <= options.max_utf16_units) return text::copy(result, output, capacity, Status::Translated);
                }
            }
        }
    }
    return Status::Unchanged;
}

Status Dictionary::split(std::string_view input, char* output, std::size_t capacity, const Options& options) {
    if (input.empty() || input.size() > max_text_bytes || options.limits.max_depth < 2) return Status::Unchanged;
    const bool english = source_language() == "en";
    std::array<char, max_text_bytes + 1> result, word;
    for (const bool strong : {true, false}) {
        if (!strong && english) break;
        bool translated = false, separated = false;
        std::size_t start = 0, cursor = 0, written = 0, segments = 0;
        while (cursor <= input.size() && segments <= 24) {
            const auto boundary = cursor < input.size() ? separator(input, cursor, strong) : 0;
            if (!boundary && cursor < input.size()) {
                ++cursor;
                continue;
            }
            if (cursor == input.size() && !separated) break;
            if (english && boundary && !separated) {
                auto next = cursor + boundary;
                while (next < input.size()) {
                    const auto punctuation = separator(input, next, true);
                    const auto width = punctuation ? punctuation : separator(input, next, false);
                    if (!width) break;
                    next += width;
                }
                if (next == input.size()) return Status::Unchanged;
            }
            if (!spend_budget(0)) return Status::BudgetExceeded;
            const auto segment = input.substr(start, cursor - start);
            auto local = options;
            local.safe_only = !strong;
            local.max_utf16_units = 0;
            auto status = segment.empty() ? Status::Unchanged : lookup(segment, word.data(), word.size(), local);
            if (status == Status::Unchanged && !segment.empty() && fallback_available(*this, local)) {
                status = local.fallback->lookup(segment, word.data(), word.size(), local);
            }
            if (strong && status == Status::Unchanged && !segment.empty()) status = templates(segment, word.data(), word.size(), local, 2);
            if (status == Status::InvalidDictionary) return status;
            const auto text = status == Status::Translated ? std::string_view(word.data()) : segment;
            if (!append(result.data(), result.size(), written, text) ||
                !append(result.data(), result.size(), written, input.substr(cursor, boundary))) break;
            translated = translated || status == Status::Translated;
            if (!boundary) {
                const std::string_view complete(result.data(), written);
                if (translated && (!options.max_utf16_units || text::units(complete) <= options.max_utf16_units)) {
                    return text::copy(complete, output, capacity, Status::Translated);
                }
                break;
            }
            separated = true;
            cursor += boundary;
            start = cursor;
            ++segments;
        }
    }
    return Status::Unchanged;
}

Status Dictionary::translate_impl(std::string_view input, char* output, std::size_t capacity, const Options& options) {
    auto exact = lookup(input, output, capacity, options);
    const auto fallback = fallback_available(*this, options);
    if (exact == Status::Unchanged && fallback) exact = options.fallback->lookup(input, output, capacity, options);
    if (exact != Status::Unchanged) return exact;
    const auto rule = templates(input, output, capacity, options, 1);
    if (rule != Status::Unchanged) return rule;
    if (fallback) {
        auto secondary = options;
        secondary.fallback = this;
        const auto fallback_rule = options.fallback->templates(input, output, capacity, secondary, 1);
        if (fallback_rule != Status::Unchanged) return fallback_rule;
    }
    const auto parts = split(input, output, capacity, options);
    if (parts != Status::Unchanged) return parts;
    return text::copy(input, output, capacity, Status::Unchanged);
}

Status Dictionary::translate(std::string_view input, char* output, std::size_t capacity, const Options& options) {
    if (input.size() > max_text_bytes) return Status::TooLong;
    if (input.size() > options.limits.max_input_bytes) return text::copy(input, output, capacity, Status::TooLong);
    Budget allowance(options.limits);
    struct BudgetBinding {
        BudgetBinding(Budget*& slot, Budget* value) : slot(slot), previous(slot) { slot = value; }
        ~BudgetBinding() { slot = previous; }
        Budget*& slot;
        Budget* previous;
    } active(budget_, &allowance);
    Budget* unused = nullptr;
    BudgetBinding secondary(fallback_available(*this, options) ? options.fallback->budget_ : unused, &allowance);
    std::array<char, max_text_bytes + 1> result;
    if (!allowance.allow(0, false)) return text::copy(input, output, capacity, allowance.status);
    const auto status = translate_impl(input, result.data(), result.size(), options);
    if (!allowance.allow(0, false)) return text::copy(input, output, capacity, allowance.status);
    if (status != Status::Translated && status != Status::Unchanged) return status;
    return text::copy(result.data(), output, capacity, status);
}

}
