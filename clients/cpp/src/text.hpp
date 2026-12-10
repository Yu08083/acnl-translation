#pragma once

#include "acnl/dictionary.hpp"

namespace acnl::text {

inline constexpr unsigned mode_sequence[5][5] = {{0, 2, 1, 3, 4}, {1, 0, 2, 3, 4},
    {2, 3, 1, 0, 4}, {3, 2, 1, 0, 4}, {4, 0, 2, 1, 3}};

bool decode(std::string_view input, std::size_t& cursor, char32_t& point);
std::size_t units(std::string_view input);
Status copy(std::string_view input, char* output, std::size_t capacity, Status status);

}
