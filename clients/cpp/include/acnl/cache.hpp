#pragma once

#include "acnl/dictionary.hpp"

namespace acnl {

using Sha256Digest = std::array<unsigned char, 32>;
using UpdateProgress = bool (*)(std::uint64_t copied, std::uint64_t total, void* user_data);

enum class UpdateStatus { Installed, SameOrOlder, Cancelled, InvalidFile, IoError };

bool open_cached(Dictionary& dictionary, const char* prefix, Verification verification = Verification::Checksum);
bool rollback_cached(const char* prefix);
UpdateStatus install_cached(const char* prefix, const char* staging, std::uint64_t size, const Sha256Digest& digest,
                            UpdateProgress progress = nullptr, void* user_data = nullptr);
bool parse_sha256(std::string_view hex, Sha256Digest& digest);

}
