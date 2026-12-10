#pragma once

#include <cstdint>

namespace collective_study {
struct Level {
    unsigned divisor;
    std::uint64_t extra_bytes;
    std::uint64_t margin_cost;
    bool spread;
    bool room;
};

// Called on an observed NIC PAUSE rising edge, with one coherent Leaf snapshot.
// The two hardware presets are half and all of this model's ingress alpha (1/16).
inline Level choose_level(std::uint64_t shared_capacity, std::uint64_t egress,
                          std::uint64_t peak_pg, std::uint64_t xoff, std::uint64_t guard) {
    const auto wide_limit = shared_capacity / 16;
    const auto extra = egress < wide_limit ? wide_limit - egress : 0;
    const auto xoff_fall = extra / 16 + (extra % 16 != 0);
    const auto cost = extra + xoff_fall;
    const bool spread = egress != 0 && peak_pg <= egress / 2;
    const auto margin = xoff > peak_pg ? xoff - peak_pg : 0;
    const bool room = margin >= guard && margin - guard >= cost;
    return {spread && room ? 16u : 32u, extra, cost, spread, room};
}
}  // namespace collective_study
