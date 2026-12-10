#pragma once

#include "acnl/dictionary.hpp"

#include <chrono>

namespace acnl {

struct Dictionary::Budget {
    using Clock = std::chrono::steady_clock;

    explicit Budget(const ResourceLimits& limits)
        : steps(limits.max_operations), file_reads(limits.max_file_reads), file_bytes(limits.max_file_bytes),
          cancel_requested(limits.cancel_requested), user_data(limits.user_data),
          timed(limits.timeout_us != 0), deadline(timed ? Clock::now() + std::chrono::microseconds(limits.timeout_us) : Clock::time_point{}) {}

    bool allow(std::size_t bytes, bool file_read) {
        if (status != Status::Unchanged) return false;
        if (cancel_requested && cancel_requested(user_data)) {
            status = Status::Cancelled;
            return false;
        }
        if (!steps || (file_read && (!file_reads || bytes > file_bytes)) || (timed && Clock::now() >= deadline)) {
            status = Status::BudgetExceeded;
            return false;
        }
        --steps;
        if (file_read) {
            --file_reads;
            file_bytes -= static_cast<std::uint32_t>(bytes);
        }
        return true;
    }

    std::uint32_t steps;
    std::uint32_t file_reads;
    std::uint32_t file_bytes;
    bool (*cancel_requested)(void*);
    void* user_data;
    bool timed;
    Clock::time_point deadline;
    Status status = Status::Unchanged;
};

}
