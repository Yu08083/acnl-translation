#include "acnl/dictionary.hpp"
#include "budget.hpp"
#include "text.hpp"

#include <algorithm>
#include <cstring>
#include <limits>
#include <tuple>

namespace acnl {
namespace {

constexpr std::uint32_t header_size = 96;
constexpr std::uint32_t index_size = 12;
constexpr std::uint32_t record_size = 44;
constexpr std::uint32_t template_size = 36;
constexpr std::uint32_t relation_size = 8;
constexpr std::uint32_t offensive = 0x80000000;
constexpr std::uint32_t context_required = 0x40000000;
constexpr std::uint32_t alias = 0x20000000;
constexpr std::uint32_t safe_segment = 0x10000000;
constexpr std::uint32_t category_mask = 0x0FFFFFFF;
constexpr std::uint32_t crc_offset = 48;
constexpr auto invalid = std::numeric_limits<std::size_t>::max();

std::uint32_t little16(const unsigned char* input) {
    return static_cast<std::uint32_t>(input[0]) | (static_cast<std::uint32_t>(input[1]) << 8);
}

std::uint32_t little32(const unsigned char* input) {
    return little16(input) | (little16(input + 2) << 16);
}

std::int32_t signed32(std::uint32_t value) {
    return value < 0x80000000 ? static_cast<std::int32_t>(value) :
        std::numeric_limits<std::int32_t>::min() + static_cast<std::int32_t>(value & 0x7FFFFFFF);
}

constexpr std::array<std::uint32_t, 256> make_crc_table() {
    std::array<std::uint32_t, 256> table{};
    for (std::uint32_t index = 0; index < table.size(); ++index) {
        auto value = index;
        for (unsigned bit = 0; bit < 8; ++bit) value = (value >> 1) ^ ((value & 1) ? 0xEDB88320U : 0);
        table[index] = value;
    }
    return table;
}

constexpr auto crc_table = make_crc_table();

bool valid_version(std::string_view value) {
    unsigned sections = 0, digits = 0;
    for (const char digit : value) {
        if (digit == '.' && digits) {
            ++sections;
            digits = 0;
        } else if (digit >= '0' && digit <= '9') {
            if (++digits > 9) return false;
        } else {
            return false;
        }
    }
    return sections == 2 && digits != 0;
}

unsigned context_score(std::string_view requested, std::string_view supplied) {
    unsigned score = 0;
    while (!supplied.empty()) {
        const auto end = supplied.find('\x1f');
        const auto tag = supplied.substr(0, end);
        auto options = requested;
        while (!options.empty()) {
            const auto cut = options.find_first_of(",\x1f");
            if (options.substr(0, cut) == tag) {
                ++score;
                break;
            }
            if (cut == options.npos) break;
            options.remove_prefix(cut + 1);
        }
        if (end == supplied.npos) break;
        supplied.remove_prefix(end + 1);
    }
    return score;
}

}

Dictionary::Dictionary(unsigned cached_pages, unsigned cached_keys)
    : page_count_(std::min(cached_pages, max_cached_pages)), hot_count_(std::min(cached_keys, max_cached_keys)) {}

Dictionary::~Dictionary() { close(); }

bool Dictionary::open(const char* path, Verification verification) {
    close();
    if (!path || !(file_ = std::fopen(path, "rb"))) return false;
    if (std::setvbuf(file_, nullptr, _IONBF, 0) != 0) {
        close();
        return false;
    }
    std::array<unsigned char, header_size> header{};
    bool valid = std::fseek(file_, 0, SEEK_END) == 0;
    const long size = valid ? std::ftell(file_) : -1;
    valid = size >= static_cast<long>(header_size) && static_cast<std::uint64_t>(size) < 0x80000000;
    if (!valid) {
        close();
        return false;
    }
    file_size_ = static_cast<std::uint32_t>(size);
    valid = read_file(0, header.data(), header.size()) && std::memcmp(header.data(), "ACNLTRDB", 8) == 0 &&
        little16(header.data() + 8) == 1 && little16(header.data() + 10) == header_size &&
        little32(header.data() + 12) == 0x01020304 && little32(header.data() + 28) == header_size &&
        little32(header.data() + 44) == file_size_ && little32(header.data() + 56) == max_text_bytes &&
        std::all_of(header.begin() + 72, header.end(), [](unsigned char byte) { return byte == 0; });
    keys_ = little32(header.data() + 16);
    records_ = little32(header.data() + 20);
    categories_ = little32(header.data() + 24);
    record_offset_ = little32(header.data() + 32);
    category_offset_ = little32(header.data() + 36);
    string_offset_ = little32(header.data() + 40);
    templates_ = little32(header.data() + 64);
    relations_ = little32(header.data() + 68);
    valid = valid && keys_ <= records_ && categories_ <= records_ &&
        record_offset_ == header_size + static_cast<std::uint64_t>(keys_) * index_size &&
        category_offset_ == record_offset_ + static_cast<std::uint64_t>(records_) * record_size &&
        templates_ <= 100000 && relations_ <= records_ && string_offset_ == category_offset_ + static_cast<std::uint64_t>(categories_) * 4 +
            static_cast<std::uint64_t>(templates_) * template_size + static_cast<std::uint64_t>(relations_) * relation_size &&
        string_offset_ <= file_size_ - 2;
    std::string_view version, language;
    valid = valid && read_text(little32(header.data() + 52), version_.data(), version_.size(), version) && valid_version(version) &&
        read_text(little32(header.data() + 60), language_.data(), language_.size(), language) && language.size() >= 2 &&
        std::all_of(language.begin(), language.end(), [](char letter) {
            return (letter >= 'a' && letter <= 'z') || (letter >= '0' && letter <= '9') || letter == '_';
        });
    if (valid && verification != Verification::Header) valid = scan_checksum(little32(header.data() + crc_offset));
    if (valid && verification == Verification::Full) valid = verify_structure();
    if (!valid) close();
    return valid;
}

void Dictionary::close() {
    if (file_) std::fclose(file_);
    file_ = nullptr;
    file_size_ = keys_ = records_ = categories_ = templates_ = relations_ = record_offset_ = category_offset_ = string_offset_ = 0;
    version_[0] = '\0';
    language_[0] = '\0';
    clear_cache();
    reset_metrics();
}

void Dictionary::clear_cache() {
    clock_ = 0;
    for (auto& page : pages_) page.touched = 0;
    for (auto& key : hot_) {
        key.touched = 0;
        key.pinned = false;
    }
}

std::string_view Dictionary::version() const { return version_.data(); }
std::string_view Dictionary::source_language() const { return language_.data(); }
std::uint32_t Dictionary::key_count() const { return keys_; }
Metrics Dictionary::metrics() const { return metrics_; }
void Dictionary::reset_metrics() { metrics_ = {}; }

bool Dictionary::scan_checksum(std::uint32_t expected) {
    std::array<unsigned char, 4096> block;
    auto checksum = 0xFFFFFFFFU;
    if (std::fseek(file_, 0, SEEK_SET) != 0) return false;
    for (std::uint32_t offset = 0; offset < file_size_;) {
        const auto size = std::min<std::size_t>(block.size(), file_size_ - offset);
        ++metrics_.reads;
        if (std::fread(block.data(), 1, size, file_) != size) return false;
        metrics_.bytes += size;
        if (!offset) std::fill_n(block.data() + crc_offset, 4, 0);
        for (std::size_t index = 0; index < size; ++index) checksum = crc_table[(checksum ^ block[index]) & 0xFF] ^ (checksum >> 8);
        offset += static_cast<std::uint32_t>(size);
    }
    return (checksum ^ 0xFFFFFFFFU) == expected;
}

bool Dictionary::read_file(std::uint32_t offset, void* output, std::size_t count) {
    if (offset > file_size_ || count > file_size_ - offset || !spend_budget(count, true) ||
        std::fseek(file_, static_cast<long>(offset), SEEK_SET) != 0) return false;
    ++metrics_.reads;
    if (std::fread(output, 1, count, file_) != count) return false;
    metrics_.bytes += count;
    return true;
}

bool Dictionary::spend_budget(std::size_t read_bytes, bool file_read) {
    return !budget_ || budget_->allow(read_bytes, file_read);
}

bool Dictionary::read(std::uint32_t offset, void* output, std::size_t count) {
    if (offset > file_size_ || count > file_size_ - offset || !spend_budget(0)) return false;
    if (!page_count_) return read_file(offset, output, count);
    auto* destination = static_cast<unsigned char*>(output);
    while (count) {
        const auto start = offset - offset % page_size;
        auto* page = std::find_if(pages_.data(), pages_.data() + page_count_, [start](const Page& candidate) {
            return candidate.touched && candidate.offset == start;
        });
        if (page == pages_.data() + page_count_) {
            page = std::min_element(pages_.data(), page, [](const Page& first, const Page& second) {
                return first.touched < second.touched;
            });
            page->touched = 0;
            if (!read_file(static_cast<std::uint32_t>(start), page->data.data(), std::min<std::size_t>(page_size, file_size_ - start))) return false;
            page->offset = static_cast<std::uint32_t>(start);
        } else {
            ++metrics_.page_hits;
        }
        page->touched = ++clock_;
        const auto within = offset - start;
        const auto copied = std::min(count, page_size - within);
        std::memcpy(destination, page->data.data() + within, copied);
        destination += copied;
        offset += static_cast<std::uint32_t>(copied);
        count -= copied;
    }
    return true;
}

bool Dictionary::read_index(std::uint32_t index, Index& value) {
    std::array<unsigned char, index_size> bytes;
    if (index >= keys_ || !read(header_size + index * index_size, bytes.data(), bytes.size())) return false;
    value = {little32(bytes.data()), little32(bytes.data() + 4), little32(bytes.data() + 8)};
    return value.key != 0 && value.first < records_ && value.count > 0 && value.count <= 4096 && value.count <= records_ - value.first;
}

bool Dictionary::read_record(std::uint32_t index, Record& value) {
    std::array<unsigned char, record_size> bytes;
    if (index >= records_ || !read(record_offset_ + index * record_size, bytes.data(), bytes.size())) return false;
    value.raw = little32(bytes.data());
    value.category = little32(bytes.data() + 4);
    value.context = little32(bytes.data() + 8);
    value.priority = signed32(little32(bytes.data() + 12));
    for (unsigned mode = 0; mode < value.modes.size(); ++mode) value.modes[mode] = little32(bytes.data() + 16 + mode * 4);
    value.alternatives = little32(bytes.data() + 36);
    value.slots = little32(bytes.data() + 40);
    const auto valid_slots = (1U << (1 + static_cast<unsigned>(SlotType::QuantityPlural))) - 1;
    return value.raw != 0 && value.modes[0] != 0 && (value.category & category_mask) < categories_ && (value.slots & ~valid_slots) == 0;
}

bool Dictionary::read_template(std::uint32_t index, Template& value) {
    std::array<unsigned char, template_size> bytes;
    if (index >= templates_ || !read(category_offset_ + categories_ * 4 + index * template_size, bytes.data(), bytes.size())) return false;
    value.raw = little32(bytes.data());
    value.normalized = little32(bytes.data() + 4);
    value.category = little32(bytes.data() + 8);
    value.slots = little32(bytes.data() + 12);
    for (unsigned mode = 0; mode < value.modes.size(); ++mode) value.modes[mode] = little32(bytes.data() + 16 + mode * 4);
    if (!value.raw || !value.normalized || !value.category || !value.modes[0] || !value.slots) return false;
    for (auto slots = value.slots; slots; slots >>= 8) {
        if (!(slots & 0xFF) || (slots & 0xFF) > 1 + static_cast<unsigned>(SlotType::QuantityPlural)) return false;
    }
    return true;
}

bool Dictionary::read_relation(std::uint32_t record, char* output, std::size_t capacity, std::string_view& value) {
    const auto start = string_offset_ - relations_ * relation_size;
    std::array<unsigned char, relation_size> bytes;
    std::uint32_t low = 0, high = relations_;
    while (low < high) {
        const auto middle = low + (high - low) / 2;
        if (!read(start + middle * relation_size, bytes.data(), bytes.size())) return false;
        const auto item = little32(bytes.data());
        if (item >= records_) return false;
        if (record == item) return read_text(little32(bytes.data() + 4), output, capacity, value) && !value.empty();
        if (record < item) high = middle;
        else low = middle + 1;
    }
    output[0] = '\0';
    value = {};
    return true;
}

bool Dictionary::read_text(std::uint32_t offset, char* output, std::size_t capacity, std::string_view& value) {
    std::array<unsigned char, 2> length;
    if (offset > file_size_ - string_offset_ - 2 || !read(string_offset_ + offset, length.data(), length.size())) return false;
    const auto size = little16(length.data());
    if (size >= capacity || size > max_text_bytes || (offset == 0) != (size == 0) ||
        !read(string_offset_ + offset + 2, output, size)) return false;
    output[size] = '\0';
    value = {output, size};
    return text::units(value) != invalid;
}

bool Dictionary::read_category(std::uint32_t index, char* output, std::size_t capacity, std::string_view& value) {
    std::array<unsigned char, 4> offset;
    return index < categories_ && read(category_offset_ + index * 4, offset.data(), offset.size()) &&
        read_text(little32(offset.data()), output, capacity, value) && !value.empty();
}

bool Dictionary::verify_structure() {
    std::array<char, max_text_bytes + 1> current, previous;
    std::string_view value;
    for (std::uint32_t offset = 0; offset < file_size_ - string_offset_;) {
        if (!read_text(offset, current.data(), current.size(), value)) return false;
        offset += 2 + static_cast<std::uint32_t>(value.size());
    }
    for (std::uint32_t index = 0; index < categories_; ++index) {
        if (!read_category(index, current.data(), current.size(), value)) return false;
    }
    std::size_t prior_size = 0;
    std::uint32_t expected = 0;
    for (std::uint32_t index = 0; index < keys_; ++index) {
        Index entry;
        if (!read_index(index, entry) || entry.first != expected ||
            !read_text(entry.key, current.data(), current.size(), value) ||
            value <= std::string_view(previous.data(), prior_size)) return false;
        prior_size = value.size();
        std::memcpy(previous.data(), value.data(), prior_size);
        expected += entry.count;
    }
    if (expected != records_) return false;
    for (std::uint32_t index = 0; index < records_; ++index) {
        Record record;
        if (!read_record(index, record) || !read_text(record.raw, current.data(), current.size(), value) ||
            !read_text(record.context, current.data(), current.size(), value) ||
            ((record.category & context_required) && value.empty()) ||
            !read_text(record.alternatives, current.data(), current.size(), value)) return false;
        for (const auto mode : record.modes) {
            if (!read_text(mode, current.data(), current.size(), value)) return false;
        }
    }
    for (std::uint32_t index = 0; index < templates_; ++index) {
        Template rule;
        if (!read_template(index, rule) || !read_text(rule.raw, current.data(), current.size(), value) ||
            !read_text(rule.normalized, current.data(), current.size(), value) ||
            !read_text(rule.category, current.data(), current.size(), value)) return false;
        for (const auto mode : rule.modes) {
            if (!read_text(mode, current.data(), current.size(), value)) return false;
        }
    }
    const auto relation_start = string_offset_ - relations_ * relation_size;
    std::uint32_t previous_record = 0;
    for (std::uint32_t index = 0; index < relations_; ++index) {
        std::array<unsigned char, relation_size> bytes;
        if (!read(relation_start + index * relation_size, bytes.data(), bytes.size())) return false;
        const auto record = little32(bytes.data());
        if (record >= records_ || (index && record <= previous_record) ||
            !read_text(little32(bytes.data() + 4), current.data(), current.size(), value) || value.empty()) return false;
        previous_record = record;
    }
    return true;
}

bool Dictionary::find(std::string_view key, Index& value, bool pin) {
    auto* end = hot_.data() + hot_count_;
    for (auto* item = hot_.data(); item != end; ++item) {
        if (item->touched && key == std::string_view(item->bytes.data(), item->size)) {
            ++metrics_.key_hits;
            item->touched = ++clock_;
            item->pinned = item->pinned || pin;
            value = item->index;
            return true;
        }
    }
    value = {};
    std::array<char, max_text_bytes + 1> buffer;
    std::uint32_t low = 0, high = keys_;
    while (low < high) {
        const auto middle = low + (high - low) / 2;
        Index entry;
        std::string_view candidate;
        if (!read_index(middle, entry) || !read_text(entry.key, buffer.data(), buffer.size(), candidate)) return false;
        if (key == candidate) {
            value = entry;
            break;
        }
        if (key < candidate) high = middle;
        else low = middle + 1;
    }
    if (key.size() <= hot_key_bytes) {
        auto* oldest = end;
        for (auto* item = hot_.data(); item != end; ++item) {
            if (!item->pinned && (oldest == end || item->touched < oldest->touched)) oldest = item;
        }
        if (oldest != end) {
            oldest->touched = ++clock_;
            oldest->index = value;
            oldest->size = static_cast<unsigned char>(key.size());
            oldest->pinned = pin && value.count;
            std::memcpy(oldest->bytes.data(), key.data(), key.size());
        }
    }
    return true;
}

bool Dictionary::prime(std::string_view input) {
    std::array<char, max_text_bytes + 1> normalized;
    const auto result = normalize(input, normalized.data(), normalized.size(), source_language() == "ja");
    Index match;
    return file_ && result.status == Status::Translated && result.size <= hot_key_bytes &&
        find({normalized.data(), result.size}, match, true) && match.count;
}

Status Dictionary::lookup(std::string_view input, char* output, std::size_t capacity, const Options& options,
                          char* series_output, std::size_t series_capacity) {
    if (!file_) return Status::InvalidDictionary;
    std::array<char, max_text_bytes + 1> buffer;
    const auto normalized = normalize(input, buffer.data(), buffer.size(), source_language() == "ja");
    if (normalized.status == Status::InvalidText) return normalized.status;
    if (normalized.status != Status::Translated) return text::copy(input, output, capacity, Status::TooLong);
    if (!normalized.size) return text::copy(input, output, capacity, Status::Unchanged);
    Index match;
    if (!find({buffer.data(), normalized.size}, match)) return Status::InvalidDictionary;
    if (!match.count) return text::copy(input, output, capacity, Status::Unchanged);

    std::array<char, max_text_bytes + 1> best;
    std::size_t best_size = 0;
    std::uint32_t best_primary = 0;
    std::uint32_t best_record = 0;
    std::tuple<bool, unsigned, std::int32_t, bool> best_score{};
    bool tied = false;
    bool found = false;
    const auto preferred = std::min(4U, static_cast<unsigned>(options.mode));
    for (std::uint32_t index = 0; index < match.count; ++index) {
        Record record;
        if (!read_record(match.first + index, record)) return Status::InvalidDictionary;
        if (!options.allow_offensive && (record.category & offensive)) continue;
        if (options.safe_only && !(record.category & safe_segment)) continue;
        if (options.slot_types && !(options.slot_types & record.slots)) continue;
        std::string_view candidate;
        if (!options.category.empty()) {
            if (!read_category(record.category & category_mask, buffer.data(), buffer.size(), candidate)) return Status::InvalidDictionary;
            if (candidate != options.category) continue;
        }
        if (!options.series.empty()) {
            if (!read_relation(match.first + index, buffer.data(), buffer.size(), candidate)) return Status::InvalidDictionary;
            if (!context_score(options.series, candidate)) continue;
        }
        unsigned context = 0;
        if (!options.context.empty() && record.context) {
            if (!read_text(record.context, buffer.data(), buffer.size(), candidate)) return Status::InvalidDictionary;
            context = context_score(options.context, candidate);
        }
        if (!context && !options.slot_types && (record.category & context_required)) continue;
        if (!read_text(record.raw, buffer.data(), buffer.size(), candidate)) return Status::InvalidDictionary;
        const bool exact = candidate == input && (record.priority > 4 || context || !options.category.empty() || options.slot_types);
        const auto score = std::make_tuple(exact, context, record.priority, !(record.category & alias));
        if (found && score < best_score) continue;
        const auto& order = text::mode_sequence[preferred];
        const auto* first_mode = std::find_if(std::begin(order), std::end(order), [&record](unsigned mode) {
            return record.modes[mode] != 0;
        });
        const auto primary = record.modes[*first_mode];
        if (found && score == best_score) {
            tied = tied || primary != best_primary;
            if (tied || best_size) continue;
        } else {
            found = true;
            tied = false;
            best_score = score;
            best_primary = primary;
            best_size = 0;
        }
        candidate = {};
        for (const auto mode : order) {
            if (!record.modes[mode]) continue;
            if (!read_text(record.modes[mode], buffer.data(), buffer.size(), candidate)) return Status::InvalidDictionary;
            if (!options.max_utf16_units || text::units(candidate) <= options.max_utf16_units) break;
            candidate = {};
        }
        if (candidate.empty() && record.alternatives) {
            std::string_view alternatives;
            if (!read_text(record.alternatives, buffer.data(), buffer.size(), alternatives)) return Status::InvalidDictionary;
            while (!alternatives.empty()) {
                const auto end = alternatives.find('\x1f');
                const auto alternative = alternatives.substr(0, end);
                if (!options.max_utf16_units || text::units(alternative) <= options.max_utf16_units) {
                    candidate = alternative;
                    break;
                }
                if (end == alternatives.npos) break;
                alternatives.remove_prefix(end + 1);
            }
        }
        if (candidate.empty()) continue;
        best_size = candidate.size();
        best_record = match.first + index;
        std::memcpy(best.data(), candidate.data(), best_size);
    }
    if (!best_size || tied) return text::copy(input, output, capacity, Status::Unchanged);
    if (series_output && series_capacity) {
        std::string_view series;
        if (!read_relation(best_record, series_output, series_capacity, series)) return Status::InvalidDictionary;
    }
    return text::copy({best.data(), best_size}, output, capacity, Status::Translated);
}

}
