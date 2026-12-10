#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <string_view>

namespace acnl {

enum class Mode : unsigned { Standard, Casual, Compact, Gaming, Formal };
enum class Status { Translated, Unchanged, InvalidText, TooLong, BufferTooSmall, InvalidDictionary, BudgetExceeded, Cancelled };
enum class Verification { Header, Checksum, Full };
enum class SlotType : unsigned { Item, Resident, Npc, Player, Town, Quantity, Money, Time, Date, Place, Color, Action, State, Name, Number,
                                Anime, Character, Manga, LightNovel, Work, Person, Game, Food, Song, Artist, Film, Species, Team, Brand, Animal, QuantityPlural };

class Dictionary;

struct Entity {
    std::string_view source;
    std::string_view target;
    SlotType type;
    std::string_view series{};
};

struct ResourceLimits {
    std::size_t max_input_bytes = 4096;
    std::uint32_t max_operations = 32768;
    std::uint32_t max_file_reads = 512;
    std::uint32_t max_file_bytes = 524288;
    std::uint32_t timeout_us = 0;
    unsigned max_depth = 3;
    bool (*cancel_requested)(void*) = nullptr;
    void* user_data = nullptr;
};

struct Options {
    Mode mode = Mode::Gaming;
    std::string_view context;
    std::string_view category;
    std::string_view series;
    std::size_t max_utf16_units = 0;
    bool allow_offensive = false;
    std::uint32_t slot_types = 0;
    const Entity* entities = nullptr;
    std::size_t entity_count = 0;
    bool safe_only = false;
    Dictionary* fallback = nullptr;
    ResourceLimits limits;
};

struct Metrics {
    std::uint64_t reads = 0;
    std::uint64_t bytes = 0;
    std::uint64_t page_hits = 0;
    std::uint64_t key_hits = 0;
};

struct Conversion {
    Status status;
    std::size_t size;
};

Conversion utf8_to_utf16(std::string_view input, char16_t* output, std::size_t capacity);
Conversion utf16_to_utf8(std::u16string_view input, char* output, std::size_t capacity);
Conversion normalize(std::string_view input, char* output, std::size_t capacity, bool fold_kana = true);

class Dictionary {
public:
    static constexpr std::size_t max_text_bytes = 4096;

    explicit Dictionary(unsigned cached_pages = 8, unsigned cached_keys = 16);
    ~Dictionary();
    Dictionary(const Dictionary&) = delete;
    Dictionary& operator=(const Dictionary&) = delete;

    bool open(const char* path, Verification verification = Verification::Checksum);
    void close();
    void clear_cache();
    std::string_view version() const;
    std::string_view source_language() const;
    std::uint32_t key_count() const;
    Metrics metrics() const;
    void reset_metrics();
    bool prime(std::string_view input);
    Status translate(std::string_view input, char* output, std::size_t capacity, const Options& options = {});

private:
    static constexpr std::size_t page_size = 1024;
    static constexpr std::size_t hot_key_bytes = 95;
    static constexpr unsigned max_cached_pages = 8;
    static constexpr unsigned max_cached_keys = 16;

    struct Index {
        std::uint32_t key;
        std::uint32_t first;
        std::uint32_t count;
    };

    struct Record {
        std::uint32_t raw;
        std::uint32_t category;
        std::uint32_t context;
        std::int32_t priority;
        std::array<std::uint32_t, 5> modes;
        std::uint32_t alternatives;
        std::uint32_t slots;
    };

    struct Template {
        std::uint32_t raw;
        std::uint32_t normalized;
        std::uint32_t category;
        std::uint32_t slots;
        std::array<std::uint32_t, 5> modes;
    };

    struct Page {
        std::uint64_t touched = 0;
        std::uint32_t offset = 0;
        std::array<unsigned char, page_size> data;
    };

    struct Key {
        std::uint64_t touched = 0;
        Index index{};
        std::array<char, hot_key_bytes> bytes;
        unsigned char size = 0;
        bool pinned = false;
    };

    struct Budget;

    bool scan_checksum(std::uint32_t expected);
    bool verify_structure();
    bool read_file(std::uint32_t offset, void* output, std::size_t count);
    bool spend_budget(std::size_t read_bytes, bool file_read = false);
    bool read(std::uint32_t offset, void* output, std::size_t count);
    bool read_index(std::uint32_t index, Index& value);
    bool read_record(std::uint32_t index, Record& value);
    bool read_template(std::uint32_t index, Template& value);
    bool read_relation(std::uint32_t record, char* output, std::size_t capacity, std::string_view& value);
    bool read_text(std::uint32_t offset, char* output, std::size_t capacity, std::string_view& value);
    bool read_category(std::uint32_t index, char* output, std::size_t capacity, std::string_view& value);
    bool find(std::string_view key, Index& value, bool pin = false);
    Status lookup(std::string_view input, char* output, std::size_t capacity, const Options& options,
                  char* series_output = nullptr, std::size_t series_capacity = 0);
    Status templates(std::string_view input, char* output, std::size_t capacity, const Options& options, unsigned depth);
    Status split(std::string_view input, char* output, std::size_t capacity, const Options& options);
    Status translate_impl(std::string_view input, char* output, std::size_t capacity, const Options& options);

    std::FILE* file_ = nullptr;
    std::uint32_t file_size_ = 0;
    std::uint32_t keys_ = 0;
    std::uint32_t records_ = 0;
    std::uint32_t categories_ = 0;
    std::uint32_t templates_ = 0;
    std::uint32_t relations_ = 0;
    std::uint32_t record_offset_ = 0;
    std::uint32_t category_offset_ = 0;
    std::uint32_t string_offset_ = 0;
    std::array<char, 32> version_{};
    std::array<char, 32> language_{};
    unsigned page_count_;
    unsigned hot_count_;
    std::uint64_t clock_ = 0;
    Metrics metrics_{};
    std::array<Page, max_cached_pages> pages_;
    std::array<Key, max_cached_keys> hot_;
    Budget* budget_ = nullptr;
};

}
