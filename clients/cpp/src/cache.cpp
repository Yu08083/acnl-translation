#include "acnl/cache.hpp"

#include <algorithm>
#include <array>
#include <charconv>
#include <limits>
#include <string>

#if defined(_WIN32)
#include <io.h>
#elif defined(__unix__)
#include <unistd.h>
#endif

namespace acnl {
namespace {

std::uint32_t rotate(std::uint32_t value, unsigned bits) {
    return (value >> bits) | (value << (32 - bits));
}

class Sha256 {
public:
    void add(const unsigned char* data, std::size_t size);
    Sha256Digest finish();

private:
    void compress();

    std::array<std::uint32_t, 8> hash_ = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    std::array<unsigned char, 64> block_{};
    std::uint64_t bytes_ = 0;
    std::size_t pending_ = 0;
};

void Sha256::compress() {
    constexpr std::uint32_t constants[] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    };
    std::array<std::uint32_t, 64> words;
    for (unsigned index = 0; index < 16; ++index) {
        const auto* input = block_.data() + index * 4;
        words[index] = (static_cast<std::uint32_t>(input[0]) << 24) | (static_cast<std::uint32_t>(input[1]) << 16) |
            (static_cast<std::uint32_t>(input[2]) << 8) | input[3];
    }
    for (unsigned index = 16; index < 64; ++index) {
        const auto early = words[index - 15], late = words[index - 2];
        words[index] = words[index - 16] + (rotate(early, 7) ^ rotate(early, 18) ^ (early >> 3)) + words[index - 7] +
            (rotate(late, 17) ^ rotate(late, 19) ^ (late >> 10));
    }
    auto work = hash_;
    for (unsigned index = 0; index < 64; ++index) {
        const auto first = work[7] + (rotate(work[4], 6) ^ rotate(work[4], 11) ^ rotate(work[4], 25)) +
            ((work[4] & work[5]) ^ ((~work[4]) & work[6])) + constants[index] + words[index];
        const auto second = (rotate(work[0], 2) ^ rotate(work[0], 13) ^ rotate(work[0], 22)) +
            ((work[0] & work[1]) ^ (work[0] & work[2]) ^ (work[1] & work[2]));
        work = {first + second, work[0], work[1], work[2], work[3] + first, work[4], work[5], work[6]};
    }
    for (unsigned index = 0; index < hash_.size(); ++index) hash_[index] += work[index];
}

void Sha256::add(const unsigned char* input, std::size_t size) {
    bytes_ += size;
    while (size) {
        const auto count = std::min(size, block_.size() - pending_);
        std::copy_n(input, count, block_.data() + pending_);
        input += count;
        pending_ += count;
        size -= count;
        if (pending_ == block_.size()) {
            compress();
            pending_ = 0;
        }
    }
}

Sha256Digest Sha256::finish() {
    const auto bit_count = bytes_ * 8;
    const unsigned char marker[] = {0x80};
    const unsigned char padding[64] = {};
    add(marker, sizeof(marker));
    add(padding, pending_ <= 56 ? 56 - pending_ : block_.size() + 56 - pending_);
    std::array<unsigned char, 8> length;
    for (unsigned index = 0; index < length.size(); ++index) length[index] = static_cast<unsigned char>(bit_count >> ((7 - index) * 8));
    add(length.data(), length.size());
    Sha256Digest result;
    for (unsigned index = 0; index < result.size(); ++index) result[index] = static_cast<unsigned char>(hash_[index / 4] >> ((3 - index % 4) * 8));
    return result;
}

struct Slot {
    std::string dictionary;
    std::string marker;
    std::uint64_t generation;
};

bool sync_file(std::FILE* file) {
    if (std::fflush(file) != 0) return false;
#if defined(_WIN32)
    return _commit(_fileno(file)) == 0;
#elif defined(__unix__)
    return fsync(fileno(file)) == 0;
#else
    return true;
#endif
}

std::uint64_t read_marker(const std::string& path) {
    std::FILE* marker = std::fopen(path.c_str(), "rb");
    if (!marker) return 0;
    std::array<unsigned char, 20> bytes{};
    const bool valid = std::fread(bytes.data(), 1, bytes.size(), marker) == bytes.size() && std::fgetc(marker) == EOF && !std::ferror(marker);
    std::fclose(marker);
    if (!valid || !std::equal(bytes.begin(), bytes.begin() + 4, "ACDS")) return 0;
    std::uint64_t generation = 0;
    for (unsigned index = 0; index < 8; ++index) {
        if ((bytes[4 + index] ^ bytes[12 + index]) != 0xFF) return 0;
        generation |= static_cast<std::uint64_t>(bytes[4 + index]) << (index * 8);
    }
    return generation;
}

bool publish_marker(const Slot& slot, std::uint64_t generation) {
    const auto temporary = slot.marker + ".part";
    std::FILE* output = std::fopen(temporary.c_str(), "wb");
    if (!output) return false;
    std::array<unsigned char, 20> bytes = {'A', 'C', 'D', 'S'};
    for (unsigned index = 0; index < 8; ++index) {
        bytes[4 + index] = static_cast<unsigned char>(generation >> (index * 8));
        bytes[12 + index] = bytes[4 + index] ^ 0xFF;
    }
    const bool saved = std::fwrite(bytes.data(), 1, bytes.size(), output) == bytes.size() && sync_file(output);
    const bool closed = std::fclose(output) == 0;
    if (saved && closed) {
        std::remove(slot.marker.c_str());
        if (std::rename(temporary.c_str(), slot.marker.c_str()) == 0) return true;
    }
    std::remove(temporary.c_str());
    return false;
}

std::array<Slot, 2> cache_slots(const char* prefix) {
    std::array<Slot, 2> slots;
    for (unsigned index = 0; index < slots.size(); ++index) {
        const auto base = std::string(prefix) + '.' + static_cast<char>('0' + index);
        slots[index].dictionary = base + ".bin";
        slots[index].marker = base + ".ready";
        slots[index].generation = read_marker(slots[index].marker);
    }
    if (slots[1].generation > slots[0].generation) std::swap(slots[0], slots[1]);
    return slots;
}

std::array<unsigned, 3> version_number(std::string_view version) {
    std::array<unsigned, 3> result{};
    for (auto& part : result) {
        const auto end = version.find('.');
        const auto digits = version.substr(0, end);
        std::from_chars(digits.data(), digits.data() + digits.size(), part);
        if (end != version.npos) version.remove_prefix(end + 1);
    }
    return result;
}

UpdateStatus stage(const char* path, const std::string& destination, std::uint64_t size, const Sha256Digest& digest,
                   UpdateProgress progress, void* user_data) {
    if (size < 96 || size >= 0x80000000) return UpdateStatus::InvalidFile;
    if (progress && !progress(0, size, user_data)) return UpdateStatus::Cancelled;
    std::FILE* source = std::fopen(path, "rb");
    if (!source) return UpdateStatus::IoError;
    std::FILE* output = std::fopen(destination.c_str(), "wb");
    Sha256 checksum;
    std::array<unsigned char, 8192> bytes;
    auto status = output ? UpdateStatus::Installed : UpdateStatus::IoError;
    std::uint64_t copied = 0;
    while (status == UpdateStatus::Installed && copied < size) {
        const auto count = static_cast<std::size_t>(std::min<std::uint64_t>(size - copied, bytes.size()));
        if (std::fread(bytes.data(), 1, count, source) != count) {
            status = std::ferror(source) ? UpdateStatus::IoError : UpdateStatus::InvalidFile;
        } else if (std::fwrite(bytes.data(), 1, count, output) != count) {
            status = UpdateStatus::IoError;
        } else {
            checksum.add(bytes.data(), count);
            copied += count;
            if (progress && !progress(copied, size, user_data)) status = UpdateStatus::Cancelled;
        }
    }
    if (status == UpdateStatus::Installed) {
        if (std::fgetc(source) != EOF || checksum.finish() != digest) status = UpdateStatus::InvalidFile;
        else if (std::ferror(source) || !sync_file(output)) status = UpdateStatus::IoError;
    }
    std::fclose(source);
    if (output && std::fclose(output) != 0 && status == UpdateStatus::Installed) status = UpdateStatus::IoError;
    if (status != UpdateStatus::Installed) std::remove(destination.c_str());
    return status;
}

}

bool parse_sha256(std::string_view hex, Sha256Digest& digest) {
    if (hex.size() != digest.size() * 2) return false;
    for (auto& byte : digest) {
        unsigned value = 0;
        const auto parsed = std::from_chars(hex.data(), hex.data() + 2, value, 16);
        if (parsed.ec != std::errc{} || parsed.ptr != hex.data() + 2) return false;
        byte = static_cast<unsigned char>(value);
        hex.remove_prefix(2);
    }
    return true;
}

bool open_cached(Dictionary& dictionary, const char* prefix, Verification verification) {
    if (!prefix || !*prefix) return false;
    for (const auto& slot : cache_slots(prefix)) {
        if (slot.generation && dictionary.open(slot.dictionary.c_str(), verification)) return true;
    }
    return false;
}

bool rollback_cached(const char* prefix) {
    if (!prefix || !*prefix) return false;
    const auto slots = cache_slots(prefix);
    if (!slots[1].generation || slots[0].generation == std::numeric_limits<std::uint64_t>::max()) return false;
    Dictionary previous;
    return previous.open(slots[1].dictionary.c_str()) && publish_marker(slots[1], slots[0].generation + 1);
}

UpdateStatus install_cached(const char* prefix, const char* staging, std::uint64_t size, const Sha256Digest& digest,
                            UpdateProgress progress, void* user_data) {
    if (!prefix || !*prefix || !staging || !*staging) return UpdateStatus::IoError;
    const auto slots = cache_slots(prefix);
    if (slots[0].generation == std::numeric_limits<std::uint64_t>::max()) return UpdateStatus::IoError;
    Dictionary dictionary;
    unsigned active = 0;
    if (!slots[0].generation || !dictionary.open(slots[0].dictionary.c_str())) {
        active = 1;
        if (slots[1].generation) dictionary.open(slots[1].dictionary.c_str());
    }
    const auto current = version_number(dictionary.version());
    const auto language = std::string(dictionary.source_language());
    dictionary.close();

    const auto& next = slots[1 - active];
    const auto temporary = next.dictionary + ".part";
    if (temporary == staging) return UpdateStatus::IoError;
    const auto status = stage(staging, temporary, size, digest, progress, user_data);
    if (status != UpdateStatus::Installed) return status;
    if (!dictionary.open(temporary.c_str(), Verification::Full) || (!language.empty() && language != dictionary.source_language())) {
        dictionary.close();
        std::remove(temporary.c_str());
        return UpdateStatus::InvalidFile;
    }
    const auto candidate = version_number(dictionary.version());
    dictionary.close();
    if (!language.empty() && candidate <= current) {
        std::remove(temporary.c_str());
        return UpdateStatus::SameOrOlder;
    }
    std::remove(next.marker.c_str());
    std::remove(next.dictionary.c_str());
    if (std::rename(temporary.c_str(), next.dictionary.c_str()) != 0) {
        std::remove(temporary.c_str());
        return UpdateStatus::IoError;
    }
    if (!publish_marker(next, slots[0].generation + 1)) return UpdateStatus::IoError;
    return UpdateStatus::Installed;
}

}
