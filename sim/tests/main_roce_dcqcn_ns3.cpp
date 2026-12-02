#include <array>
#include <map>
#include <set>
#include <sstream>
#include <vector>
#define private public
#include "roce.h"
#undef private
#include <cassert>
#include <cmath>
int main() {
    EventList e;
    RoceSrc::setCongestionControl(RoceSrc::CC_DCQCN);
    RoceSrc s(NULL, NULL, e, speedFromGbps(400));
    s._flow_started = true; s._highest_sent = 4096;
    s.reset_congestion_control();
    s.dcqcn_on_cnp();
    assert(s._dcqcn_current_rate == 400e9); // no immediate cut on first CNP
    assert(s._dcqcn_alpha == 1.0);
    assert(s._dcqcn_ai_rate == 160e6 && s._dcqcn_hai_rate == 400e6);
    assert(s._dcqcn_min_rate == 100e6);
    while (e.now() < timeFromUs(4.001)) assert(e.doNextEvent());
    assert(e.now() == timeFromUs(4.001));
    assert(s._dcqcn_current_rate < 400e9 && s._dcqcn_current_rate > 200e9);
    const double before = s._dcqcn_current_rate;
    s.dcqcn_on_cnp(); s.dcqcn_on_cnp();
    assert(s._dcqcn_current_rate == before);
    while (e.now() < timeFromUs(8.001)) assert(e.doNextEvent());
    assert(s._dcqcn_current_rate < before);
    s._dcqcn_current_rate = 100e9; s._dcqcn_target_rate = 200e9;
    s._dcqcn_recovery_count = 0;
    s.dcqcn_increase_rate();
    assert(s._dcqcn_current_rate == 150e9 && s._dcqcn_recovery_count == 1);
    s.dcqcn_increase_rate();
    assert(s._dcqcn_target_rate == 200e9 + 160e6);
    s.dcqcn_increase_rate();
    assert(s._dcqcn_target_rate == 200e9 + 160e6 + 400e6);
    s._dcqcn_current_rate = 1;
    s.clamp_dcqcn_rate(); assert(s._dcqcn_current_rate == 100e6);
}
