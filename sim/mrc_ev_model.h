#ifndef HTSIM_MRC_EV_MODEL_H
#define HTSIM_MRC_EV_MODEL_H

#include <algorithm>
#include <stdint.h>
#include <stdexcept>

struct MrcEncodedLayout {
    uint32_t profile_capacity;
    uint32_t active_evs;
    uint32_t physical_paths;
    uint32_t path_bits;
    double alias_ratio;
};

inline MrcEncodedLayout mrc_encoded_layout(uint32_t physical_paths,
                                           uint32_t profile_capacity) {
    if (!physical_paths || !profile_capacity)
        throw std::invalid_argument(
            "encoded MRC requires physical paths and profile capacity");
    MrcEncodedLayout layout;
    layout.profile_capacity = profile_capacity;
    layout.active_evs = profile_capacity;
    layout.physical_paths = physical_paths;
    layout.path_bits = 0;
    while (layout.path_bits < 31 &&
           (uint64_t(1) << layout.path_bits) < profile_capacity)
        ++layout.path_bits;
    layout.alias_ratio = double(layout.active_evs) / physical_paths;
    return layout;
}

inline uint32_t mrc_encoded_path(uint32_t ev,
                                 const MrcEncodedLayout& layout) {
    if (ev >= layout.active_evs)
        throw std::out_of_range("encoded MRC EV is not active");
    return ev % layout.physical_paths;
}

#endif
