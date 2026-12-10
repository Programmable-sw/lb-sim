#pragma once

#include <cstdint>
#include <limits>

namespace derived_alpha {

struct Choice {
    std::uint64_t additional;
    std::uint64_t queue_cap;
    unsigned numerator;
    unsigned denominator;
};

// The common datapath uses prospective depth > threshold to trim, so equality fits.
inline std::uint64_t threshold(std::uint64_t free, unsigned numerator, unsigned denominator) {
    const __uint128_t value = static_cast<__uint128_t>(free) * numerator / denominator;
    constexpr auto limit = std::numeric_limits<std::uint64_t>::max();
    return value > limit ? limit : static_cast<std::uint64_t>(value);
}

// This study's MMU has ingress alpha 1/16. Read all inputs from one PAUSE sample.
inline Choice select(std::uint64_t capacity, std::uint64_t queue,
                     std::uint64_t peak_pg, std::uint64_t xoff, std::uint64_t guard) {
    if (!capacity || xoff <= peak_pg || xoff - peak_pg <= guard) {
        return {0, queue, 0, 1};
    }
    const auto usable = xoff - peak_pg - guard;
    // floor(16 * usable / 17), the largest x with x + ceil(x / 16) <= usable.
    const auto additional = usable - usable / 17 - (usable % 17 != 0);
    if (!additional) {
        return {0, queue, 0, 1};
    }
    constexpr auto limit = std::numeric_limits<std::uint64_t>::max();
    const auto cap = queue > limit - additional ? limit : queue + additional;
    for (int exponent = 3; exponent >= -7; --exponent) {
        const unsigned numerator = exponent > 0 ? 1u << exponent : 1;
        const unsigned denominator = exponent < 0 ? 1u << -exponent : 1;
        if (static_cast<__uint128_t>(capacity) * numerator
            <= static_cast<__uint128_t>(cap) * denominator) {
            return {additional, cap, numerator, denominator};
        }
    }
    return {additional, cap, 0, 1};
}

} // namespace derived_alpha
