#include "acnl/dictionary.hpp"
#include "acnl/cache.hpp"

#include <charconv>
#include <chrono>
#include <cstdlib>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <string>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <psapi.h>
#elif defined(__linux__)
#include <sys/resource.h>
#include <unistd.h>
#endif

namespace {

using Clock = std::chrono::steady_clock;
using acnl::Dictionary;
using acnl::Status;

std::size_t working_set_kib(bool peak) {
#if defined(_WIN32)
    PROCESS_MEMORY_COUNTERS counters{};
    if (GetProcessMemoryInfo(GetCurrentProcess(), &counters, sizeof(counters))) {
        return (peak ? counters.PeakWorkingSetSize : counters.WorkingSetSize) / 1024;
    }
#elif defined(__linux__)
    if (peak) {
        struct rusage usage{};
        if (getrusage(RUSAGE_SELF, &usage) == 0) return static_cast<std::size_t>(usage.ru_maxrss);
    } else {
        std::ifstream stat("/proc/self/statm");
        std::size_t total = 0, resident = 0;
        if (stat >> total >> resident) return resident * static_cast<std::size_t>(sysconf(_SC_PAGESIZE)) / 1024;
    }
#else
    static_cast<void>(peak);
#endif
    return 0;
}

double microseconds(Clock::duration duration) {
    return std::chrono::duration<double, std::micro>(duration).count();
}

void print_sample(const char* name, Dictionary& dictionary, std::string_view text, std::size_t count, bool cold) {
    std::array<char, Dictionary::max_text_bytes + 1> result;
    dictionary.reset_metrics();
    const auto start = Clock::now();
    for (std::size_t index = 0; index < count; ++index) {
        if (cold) dictionary.clear_cache();
        auto status = dictionary.translate(text, result.data(), result.size());
        if (status != Status::Translated && status != Status::Unchanged) std::exit(1);
    }
    const auto elapsed = microseconds(Clock::now() - start);
    const auto metrics = dictionary.metrics();
    std::cout << ",\"" << name << "\":{\"us\":" << elapsed / count << ",\"reads\":" << static_cast<double>(metrics.reads) / count
              << ",\"bytes\":" << static_cast<double>(metrics.bytes) / count << ",\"pageHits\":" << metrics.page_hits
              << ",\"keyHits\":" << metrics.key_hits << '}';
}

int benchmark(const char* path, const char* hit, const char* miss, const char* normalized, const char* pattern, std::size_t count) {
    const auto start = Clock::now();
    Dictionary dictionary;
    if (!dictionary.open(path)) return 1;
    const auto initial_us = microseconds(Clock::now() - start);
    const auto first_memory = working_set_kib(false);
    const auto initialization = dictionary.metrics();
    std::cout << std::setprecision(10) << "{\"keys\":" << dictionary.key_count() << ",\"objectBytes\":" << sizeof(Dictionary)
              << ",\"initializationUs\":" << initial_us << ",\"initializationReads\":" << initialization.reads;
    print_sample("exactCold", dictionary, hit, count, true);
    print_sample("normalizedCold", dictionary, normalized, count, true);
    print_sample("missCold", dictionary, miss, count, true);
    dictionary.clear_cache();
    if (!dictionary.prime(hit)) return 1;
    print_sample("pinnedWarm", dictionary, hit, count, false);
    if (pattern) {
        std::array<char, Dictionary::max_text_bytes + 1> result;
        if (dictionary.translate(pattern, result.data(), result.size()) != Status::Translated) return 1;
        print_sample("templateWarm", dictionary, pattern, count, false);
    }
    const auto second_memory = working_set_kib(false);
    Dictionary uncached(0, 0);
    if (!uncached.open(path, acnl::Verification::Header)) return 1;
    print_sample("uncached", uncached, hit, count, false);
    std::cout << ",\"peakWorkingSetKiB\":" << working_set_kib(true) << ",\"sampledMeanWorkingSetKiB\":"
              << (first_memory + second_memory + working_set_kib(false)) / 3.0 << "}\n";
    return 0;
}

bool parse_size(std::string_view text, std::size_t& number) {
    const auto result = std::from_chars(text.data(), text.data() + text.size(), number);
    return result.ec == std::errc{} && result.ptr == text.data() + text.size();
}

bool apply_mode(std::string_view mode, acnl::Options& options) {
    constexpr std::array<std::string_view, 5> names = {"standard", "casual", "compact", "gaming", "formal"};
    for (unsigned index = 0; index < names.size(); ++index) {
        if (mode == names[index]) {
            options.mode = static_cast<acnl::Mode>(index);
            return true;
        }
    }
    return false;
}

int translate(Dictionary& dictionary, std::string_view query, const acnl::Options& options) {
    std::array<char, Dictionary::max_text_bytes + 1> text;
    const auto status = dictionary.translate(query, text.data(), text.size(), options);
    if (status != Status::Translated && status != Status::Unchanged && status != Status::BudgetExceeded && status != Status::Cancelled) {
        std::cerr << "Translation failed (" << static_cast<int>(status) << ")\n";
        return 1;
    }
    std::cout << text.data() << '\n';
    return 0;
}

int usage() {
    std::cerr << "acnl-dict FILE TEXT|--stdin [MODE] [CONTEXT] [MAX_UTF16_UNITS]\n"
        "acnl-dict FILE --check\nacnl-dict FILE --benchmark HIT MISS NORMALIZED QUERY_COUNT [TEMPLATE_QUERY]\n"
        "acnl-dict PREFIX --install STAGED SIZE SHA256\nacnl-dict PREFIX --rollback\nacnl-dict PREFIX --cached TEXT\n";
    return 2;
}

}

int main(int argc, char** argv) {
    if (argc < 3) return usage();
    const std::string_view command = argv[2];
    if (command == "--benchmark") {
        std::size_t count = 0;
        if ((argc != 7 && argc != 8) || !parse_size(argv[6], count) || !count) return usage();
        return benchmark(argv[1], argv[3], argv[4], argv[5], argc == 8 ? argv[7] : nullptr, count);
    }
    if (command == "--install" || command == "--cancel-install") {
        std::size_t size = 0;
        acnl::Sha256Digest hash;
        if (argc != 6 || !parse_size(argv[4], size) || !acnl::parse_sha256(argv[5], hash)) return usage();
        const auto callback = command == "--cancel-install" ? +[](std::uint64_t copied, std::uint64_t, void*) { return copied == 0; } : nullptr;
        const auto result = acnl::install_cached(argv[1], argv[3], size, hash, callback);
        std::cout << static_cast<int>(result) << '\n';
        return result == acnl::UpdateStatus::Installed ? 0 : 1;
    }
    Dictionary dictionary;
    if (command == "--rollback") return argc == 3 ? !acnl::rollback_cached(argv[1]) : usage();
    if (command == "--cached") {
        if (argc != 4) return usage();
        return acnl::open_cached(dictionary, argv[1]) ? translate(dictionary, argv[3], {}) : 1;
    }
    if (!dictionary.open(argv[1], command == "--check" ? acnl::Verification::Full : acnl::Verification::Checksum)) {
        std::cerr << "Invalid dictionary file\n";
        return 1;
    }
    if (command == "--check") {
        std::cout << dictionary.version() << ' ' << dictionary.key_count() << '\n';
        return 0;
    }
    acnl::Options options;
    if (argc > 6 || (argc >= 4 && !apply_mode(argv[3], options))) return usage();
    if (argc >= 5) options.context = argv[4];
    if (argc >= 6 && !parse_size(argv[5], options.max_utf16_units)) return usage();
    if (command == "--stdin") {
        std::string line;
        while (std::getline(std::cin, line)) {
            if (translate(dictionary, line, options)) return 1;
        }
        return std::cin.bad() ? 1 : 0;
    }
    return translate(dictionary, command, options);
}
