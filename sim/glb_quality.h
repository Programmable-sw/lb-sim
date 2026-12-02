#ifndef HTSIM_GLB_QUALITY_H
#define HTSIM_GLB_QUALITY_H
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <stdexcept>
// PAPER_SGLB only: no transport, MMU, route selection, RNG or timers.
struct GlbQualityModel {
    std::array<double,3> thresholds{{.05,.10,.20}};
    uint64_t queue_reference_bytes=0; // zero: exact legacy queue.maxsize()
    static GlbQualityModel& instance() { static GlbQualityModel model;return model; }
    bool setThresholds(const std::array<double,3>& v) {
        if (!std::isfinite(v[0]) || !std::isfinite(v[1]) || !std::isfinite(v[2]) ||
            !(0<v[0] && v[0]<v[1] && v[1]<v[2] && v[2]<1)) return false;
        thresholds=v;return true;
    }
    uint8_t level(double score) const {
        if(score<thresholds[0])return 0;
        if(score<thresholds[1])return 1;
        if(score<thresholds[2])return 2;
        return 3;
    }
    double queueFraction(uint64_t bytes,double legacy_denominator) const {
        if(queue_reference_bytes)return std::min(1.,double(bytes)/queue_reference_bytes);
        return legacy_denominator>0 ? bytes/legacy_denominator : 1.;
    }
    static std::array<double,3> calibratedThresholds(uint64_t kmin,uint64_t kmax,
            double denominator,double busy_healthy_score,double queue_weight_sum) {
        if(!kmin || kmax<=kmin || denominator<=0)
            throw std::invalid_argument("calibrated GLB requires 0 < Kmin < Kmax and positive buffer");
        return {{busy_healthy_score+queue_weight_sum*kmin/denominator,
                 busy_healthy_score+queue_weight_sum*kmax/denominator,
                 busy_healthy_score+queue_weight_sum*(2.*kmax)/denominator}};
    }
};
#endif
