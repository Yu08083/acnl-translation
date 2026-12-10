#include "text.hpp"

#include <algorithm>
#include <cstring>
#include <limits>
#include <utility>

namespace acnl {
namespace {

constexpr std::size_t invalid = std::numeric_limits<std::size_t>::max();
constexpr char32_t first_hangul = 0xAC00;
constexpr char32_t first_lead = 0x1100;
constexpr char32_t first_vowel = 0x1161;
constexpr char32_t first_tail = 0x11A7;
constexpr char32_t lead_count = 19;
constexpr char32_t vowel_count = 21;
constexpr char32_t tail_count = 28;
constexpr char32_t vowel_tail_count = vowel_count * tail_count;
constexpr char32_t hangul_count = lead_count * vowel_tail_count;

struct Decomposition { char32_t point; std::uint16_t offset; std::uint16_t size; };
struct CombiningClass { char32_t point; unsigned value; };
struct Composition { char32_t first; char32_t second; char32_t point; };
struct Range { char32_t first; char32_t last; };

#include "unicode_data.inc"

template<class Entry, std::size_t count>
const Entry* find_point(const Entry (&table)[count], char32_t point) {
    const auto* entry = std::lower_bound(table, table + count, point,
        [](const Entry& value, char32_t target) { return value.point < target; });
    return entry != table + count && entry->point == point ? entry : nullptr;
}

unsigned combining_class(char32_t point) {
    if (point < 0x300) return 0;
    const auto* entry = find_point(combining_classes, point);
    return entry ? entry->value : 0;
}

char32_t compose(char32_t first, char32_t second) {
    if (second < 0x300) return 0;
    if (first >= first_lead && first < first_lead + lead_count &&
        second >= first_vowel && second < first_vowel + vowel_count) {
        return first_hangul + (first - first_lead) * vowel_tail_count + (second - first_vowel) * tail_count;
    }
    if (first >= first_hangul && first < first_hangul + hangul_count &&
        (first - first_hangul) % tail_count == 0 && second > first_tail && second < first_tail + tail_count) {
        return first + second - first_tail;
    }
    const auto* end = std::end(compositions);
    const auto* entry = std::lower_bound(std::begin(compositions), end, std::make_pair(first, second),
        [](const Composition& value, const std::pair<char32_t, char32_t>& target) {
            return std::make_pair(value.first, value.second) < target;
        });
    return entry != end && entry->first == first && entry->second == second ? entry->point : 0;
}

bool space(char32_t point) {
    return point == 0x20 || (point >= 0x9 && point <= 0xD) || (point >= 0x1C && point <= 0x1F) ||
        point == 0x85 || point == 0xA0 || point == 0x1680 || (point >= 0x2000 && point <= 0x200A) ||
        point == 0x2028 || point == 0x2029 || point == 0x202F || point == 0x205F || point == 0x3000;
}

bool terminal(char32_t point) {
    return point == U'!' || point == U'?' || point == U'.' || point == U',' || point == U'。' || point == U'、';
}

bool word(char32_t point) {
    if (point < 0x80) return (point >= U'a' && point <= U'z') || (point >= U'0' && point <= U'9');
    const auto* end = std::end(word_characters);
    const auto* entry = std::lower_bound(std::begin(word_characters), end, point,
        [](const Range& value, char32_t target) { return value.last < target; });
    return entry != end && point >= entry->first;
}

char32_t fold(char32_t point, bool kana) {
    if (point >= U'A' && point <= U'Z') return point + 0x20;
    if (kana && ((point >= 0x30A1 && point <= 0x30F6) || point == 0x30FD || point == 0x30FE)) return point - 0x60;
    if (point == 0x2018 || point == 0x2019 || point == 0x02BC) return U'\'';
    return point;
}

std::size_t encode(char32_t point, char bytes[4]) {
    if (point < 0x80) {
        bytes[0] = static_cast<char>(point);
        return 1;
    }
    if (point < 0x800) {
        bytes[0] = static_cast<char>(0xC0 | (point >> 6));
        bytes[1] = static_cast<char>(0x80 | (point & 0x3F));
        return 2;
    }
    if (point < 0x10000) {
        bytes[0] = static_cast<char>(0xE0 | (point >> 12));
        bytes[1] = static_cast<char>(0x80 | ((point >> 6) & 0x3F));
        bytes[2] = static_cast<char>(0x80 | (point & 0x3F));
        return 3;
    }
    bytes[0] = static_cast<char>(0xF0 | (point >> 18));
    bytes[1] = static_cast<char>(0x80 | ((point >> 12) & 0x3F));
    bytes[2] = static_cast<char>(0x80 | ((point >> 6) & 0x3F));
    bytes[3] = static_cast<char>(0x80 | (point & 0x3F));
    return 4;
}

}

namespace text {

bool decode(std::string_view input, std::size_t& cursor, char32_t& point) {
    if (cursor >= input.size()) return false;
    const auto lead = static_cast<unsigned char>(input[cursor++]);
    if (lead > 0 && lead < 0x80) {
        point = lead;
        return true;
    }
    const unsigned count = lead >= 0xC2 && lead <= 0xDF ? 1 : lead >= 0xE0 && lead <= 0xEF ? 2 : lead >= 0xF0 && lead <= 0xF4 ? 3 : 0;
    if (!count || input.size() - cursor < count) return false;
    point = lead & (0x7F >> (count + 1));
    for (unsigned index = 0; index < count; ++index) {
        const auto byte = static_cast<unsigned char>(input[cursor++]);
        if ((byte & 0xC0) != 0x80) return false;
        point = (point << 6) | (byte & 0x3F);
    }
    constexpr std::array<char32_t, 4> minima = {0, 0x80, 0x800, 0x10000};
    return point >= minima[count] && point <= 0x10FFFF && !(point >= 0xD800 && point <= 0xDFFF);
}

std::size_t units(std::string_view input) {
    std::size_t cursor = 0, count = 0;
    char32_t point = 0;
    while (cursor < input.size()) {
        if (!decode(input, cursor, point)) return invalid;
        count += point >= 0x10000 ? 2 : 1;
    }
    return count;
}

Status copy(std::string_view input, char* output, std::size_t capacity, Status status) {
    if (!output || input.size() >= capacity) return Status::BufferTooSmall;
    if (!input.empty()) std::memmove(output, input.data(), input.size());
    output[input.size()] = '\0';
    return status;
}

}

Conversion utf8_to_utf16(std::string_view input, char16_t* output, std::size_t capacity) {
    const auto size = text::units(input);
    if (size == invalid) return {Status::InvalidText, 0};
    if (!output || size >= capacity) return {Status::BufferTooSmall, size};
    std::size_t cursor = 0, written = 0;
    char32_t point = 0;
    while (cursor < input.size()) {
        text::decode(input, cursor, point);
        if (point >= 0x10000) {
            point -= 0x10000;
            output[written++] = static_cast<char16_t>(0xD800 + (point >> 10));
            point = 0xDC00 + (point & 0x3FF);
        }
        output[written++] = static_cast<char16_t>(point);
    }
    output[written] = 0;
    return {Status::Translated, written};
}

Conversion utf16_to_utf8(std::u16string_view input, char* output, std::size_t capacity) {
    std::size_t size = 0;
    for (std::size_t cursor = 0; cursor < input.size(); ++cursor) {
        char32_t point = input[cursor];
        if (point >= 0xD800 && point <= 0xDBFF) {
            if (++cursor == input.size() || input[cursor] < 0xDC00 || input[cursor] > 0xDFFF) return {Status::InvalidText, 0};
            point = 0x10000 + ((point - 0xD800) << 10) + (input[cursor] - 0xDC00);
        } else if (!point || (point >= 0xDC00 && point <= 0xDFFF)) {
            return {Status::InvalidText, 0};
        }
        char bytes[4];
        const auto count = encode(point, bytes);
        if (output && size < capacity && count < capacity - size) std::memcpy(output + size, bytes, count);
        size += count;
    }
    if (!output || size >= capacity) return {Status::BufferTooSmall, size};
    output[size] = '\0';
    return {Status::Translated, size};
}

Conversion normalize(std::string_view input, char* output, std::size_t capacity, bool fold_kana) {
    if (input.size() > Dictionary::max_text_bytes) return {Status::TooLong, input.size()};
    std::array<char32_t, Dictionary::max_text_bytes> points;
    std::size_t size = 0;
    auto append = [&](char32_t point) {
        if (size == points.size()) return false;
        auto position = size++;
        const auto combining = combining_class(point);
        while (combining && position > 0 && combining_class(points[position - 1]) > combining) {
            points[position] = points[position - 1];
            --position;
        }
        points[position] = point;
        return true;
    };
    std::size_t cursor = 0;
    while (cursor < input.size()) {
        char32_t point = 0;
        if (!text::decode(input, cursor, point)) return {Status::InvalidText, 0};
        if (point >= first_hangul && point < first_hangul + hangul_count) {
            const auto code = point - first_hangul;
            if (!append(first_lead + code / vowel_tail_count) || !append(first_vowel + code % vowel_tail_count / tail_count) ||
                (code % tail_count && !append(first_tail + code % tail_count))) return {Status::TooLong, input.size()};
        } else if (const auto* entry = point < 0xA0 ? nullptr : find_point(decompositions, point)) {
            for (unsigned index = 0; index < entry->size; ++index) {
                if (!append(decomposition_values[entry->offset + index])) return {Status::TooLong, input.size()};
            }
        } else if (!append(point)) {
            return {Status::TooLong, input.size()};
        }
    }

    std::size_t composed = 0, starter = 0;
    unsigned last_class = 0;
    for (std::size_t index = 0; index < size; ++index) {
        const auto point = points[index];
        const auto combining = combining_class(point);
        const auto replacement = composed && (!last_class || last_class < combining) ? compose(points[starter], point) : 0;
        if (replacement) {
            points[starter] = replacement;
            continue;
        }
        if (!combining) starter = composed;
        points[composed++] = point;
        last_class = combining;
    }

    std::size_t folded = 0;
    bool pending_space = false;
    bool has_word = false;
    for (std::size_t index = 0; index < composed; ++index) {
        auto point = fold(points[index], fold_kana);
        if (space(point)) {
            pending_space = folded != 0;
            continue;
        }
        if (pending_space) points[folded++] = U' ';
        pending_space = false;
        has_word = has_word || word(point);
        points[folded++] = point;
    }
    if (has_word) {
        while (folded && terminal(points[folded - 1])) --folded;
    }
    if (folded >= 2 && std::all_of(points.begin(), points.begin() + folded, [](char32_t point) { return point == U'w'; })) {
        folded = folded >= 5 ? 5 : 2;
    }
    std::size_t written = 0;
    for (std::size_t index = 0; index < folded; ++index) {
        char bytes[4];
        const auto count = encode(points[index], bytes);
        if (output && written < capacity && count < capacity - written) std::memcpy(output + written, bytes, count);
        written += count;
    }
    if (!output || written >= capacity) return {Status::BufferTooSmall, written};
    output[written] = '\0';
    return {Status::Translated, written};
}

}
