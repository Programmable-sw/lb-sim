#ifndef HTSIM_EXPERIMENT_DOWNLINK_H
#define HTSIM_EXPERIMENT_DOWNLINK_H
#include <stdint.h>
// Explicit construction-time physical capacity intervention, off by default.
// Does not alter queue discipline, thresholds, feedback or runtime scheduling.
struct ExperimentDownlink {
    bool enabled=false;
    uint32_t spine=0,leaf=0,member=0,matched=0;
    uint64_t bps=0;
    static ExperimentDownlink& instance() {static ExperimentDownlink value;return value;}
    bool matches(uint32_t s,uint32_t l,uint32_t m) const {
        return enabled && s==spine && l==leaf && m==member;
    }
};
#endif
