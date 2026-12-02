#include "../roce.h"

#include <cassert>

int main() {
    EventList eventlist;
    eventlist.setEndtime(timeFromUs((uint32_t)10));
    RoceSrc::setCongestionControl(RoceSrc::CC_NSCC);
    RoceSrc collective(NULL, NULL, eventlist, speedFromMbps((uint64_t)400000));
    RoceSrc incast(NULL, NULL, eventlist, speedFromMbps((uint64_t)400000));
    incast.set_flow_cc_override(RoceSrc::CC_DCQCN);
    assert(collective.congestionControlForDiag() == RoceSrc::CC_NSCC);
    assert(incast.congestionControlForDiag() == RoceSrc::CC_DCQCN);
    return 0;
}
