#include "acnl/dictionary.hpp"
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
        if (end == source.npos || end - start < 2 || pattern.slots == pattern.names.size() || (pattern.slots && start == 0)) return false;
        pattern.names[pattern.slots++] = source.substr(start + 1, end - start - 1);
        source.remove_prefix(end + 1);
    }
}

bool capture(std::string_view input, const Pattern& pattern, std::array<std::string_view, 4>& values, unsigned attempts) {
    if (input.substr(0, pattern.literals.front().size()) != pattern.literals.front()) return false;
    input.remove_prefix(pattern.literals.front().size());
    for (std::size_t index = 0; index < pattern.slots; ++index) {
        const auto literal = pattern.literals[index + 1];
        std::size_t stop = 0;
        if (index + 1 == pattern.slots) {
            if (input.size() <= literal.size() || input.substr(input.size() - literal.size()) != literal) return false;
            stop = input.size() - literal.size();
        } else {
            stop = input.find(literal, 1);
            for (unsigned position = 0; position < (attempts & 3) && stop != input.npos; ++position) stop = input.find(literal, stop + 1);
            attempts >>= 2;
            if (stop == input.npos) return false;
        }
        if (!stop || stop > max_capture_bytes || input.substr(0, stop).find_first_of("\n\r") != input.npos) return false;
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
    if (type == SlotType::Time) {
        const auto colon = value.find(':');
        return colon != value.npos && value.size() - colon == 3 && unsigned_value(value.substr(0, colon), 0, 23) &&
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
    if (type == SlotType::Work) return bit | slot_mask(SlotType::Anime) | slot_mask(SlotType::Manga) | slot_mask(SlotType::LightNovel);
    if (type != SlotType::Name) return bit;
    return bit | slot_mask(SlotType::Player) | slot_mask(SlotType::Town) | slot_mask(SlotType::Resident) | slot_mask(SlotType::Npc) | slot_mask(SlotType::Character);
}

bool work_slot(SlotType type) {
    return type == SlotType::Work || type == SlotType::Anime || type == SlotType::Manga || type == SlotType::LightNovel;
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

Status Dictionary::templates(std::string_view input, char* output, std::size_t capacity, const Options& options) {
    if (!templates_ || input.empty() || input.size() > 256) return Status::Unchanged;
    const bool kana = source_language() == "ja";
    std::array<char, max_capture_bytes + 1> normalized;
    const auto normalization = normalize(input, normalized.data(), normalized.size(), kana);
    if (normalization.status != Status::Translated) return Status::Unchanged;

    std::array<char, max_text_bytes + 1> buffer, candidate;
    for (std::uint32_t index = 0; index < templates_; ++index) {
        Template rule;
        if (!read_template(index, rule)) return Status::InvalidDictionary;
        std::string_view source;
        if (!options.category.empty()) {
            if (!read_text(rule.category, buffer.data(), buffer.size(), source)) return Status::InvalidDictionary;
            if (source != options.category) continue;
        }
        if (!read_text(rule.raw, buffer.data(), buffer.size(), source)) return Status::InvalidDictionary;
        Pattern pattern{};
        std::array<std::string_view, 4> captured;
        auto matching = input;
        if (!parse_pattern(source, pattern) || !capture(matching, pattern, captured, 0)) {
            if (!read_text(rule.normalized, buffer.data(), buffer.size(), source)) return Status::InvalidDictionary;
            pattern = {};
            matching = {normalized.data(), normalization.size};
            if (!parse_pattern(source, pattern) || !capture(matching, pattern, captured, 0)) continue;
        }

        const auto attempts = 1U << (2 * (pattern.slots - 1));
        for (unsigned attempt = 0; attempt < attempts; ++attempt) {
            if (attempt && !capture(matching, pattern, captured, attempt)) continue;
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
                bool supplied = false;
                std::array<char, max_capture_bytes + 1> entity_key;
                for (std::size_t entity = 0; options.entities && entity < options.entity_count; ++entity) {
                    const auto& item = options.entities[entity];
                    if (static_cast<unsigned>(item.type) > static_cast<unsigned>(SlotType::Work) || !(slot_mask(type) & (1U << static_cast<unsigned>(item.type)))) continue;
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
    return Status::Unchanged;
}

Status Dictionary::split(std::string_view input, char* output, std::size_t capacity, const Options& options) {
    if (input.empty() || input.size() > max_text_bytes) return Status::Unchanged;
    std::array<char, max_text_bytes + 1> result, word;
    for (const bool strong : {true, false}) {
        bool translated = false, separated = false;
        std::size_t start = 0, cursor = 0, written = 0, segments = 0;
        while (cursor <= input.size() && segments <= 24) {
            const auto boundary = cursor < input.size() ? separator(input, cursor, strong) : 0;
            if (!boundary && cursor < input.size()) {
                ++cursor;
                continue;
            }
            if (cursor == input.size() && !separated) break;
            const auto segment = input.substr(start, cursor - start);
            auto local = options;
            local.safe_only = !strong;
            local.max_utf16_units = 0;
            auto status = segment.empty() ? Status::Unchanged : lookup(segment, word.data(), word.size(), local);
            if (status == Status::Unchanged && !segment.empty() && fallback_available(*this, local)) {
                status = local.fallback->lookup(segment, word.data(), word.size(), local);
            }
            if (strong && status == Status::Unchanged && !segment.empty()) status = templates(segment, word.data(), word.size(), local);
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

Status Dictionary::translate(std::string_view input, char* output, std::size_t capacity, const Options& options) {
    std::array<char, max_text_bytes + 1> scratch;
    auto exact = lookup(input, scratch.data(), scratch.size(), options);
    const auto fallback = fallback_available(*this, options);
    if (exact == Status::Unchanged && fallback) exact = options.fallback->lookup(input, scratch.data(), scratch.size(), options);
    if (exact == Status::Translated) return text::copy(scratch.data(), output, capacity, exact);
    if (exact != Status::Unchanged) return exact;
    const auto rule = templates(input, output, capacity, options);
    if (rule != Status::Unchanged) return rule;
    if (fallback) {
        auto secondary = options;
        secondary.fallback = this;
        const auto fallback_rule = options.fallback->templates(input, output, capacity, secondary);
        if (fallback_rule != Status::Unchanged) return fallback_rule;
    }
    const auto parts = split(input, output, capacity, options);
    if (parts != Status::Unchanged) return parts;
    return text::copy(input, output, capacity, Status::Unchanged);
}

}
