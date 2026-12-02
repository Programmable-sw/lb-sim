// -*- c-basic-offset: 4; indent-tabs-mode: nil -*-
#include <cstdlib>
#include <array>
#include <iostream>
#include <list>
#include <map>
#include <set>
#include <sstream>
#include <vector>

#define private public
#include "roce.h"
#undef private

static void expect(bool condition, const char* message) {
    if (!condition) {
        std::cerr << message << std::endl;
        std::exit(1);
    }
}

int main() {
    EventList eventlist;
    RoceSrc src(NULL, NULL, eventlist, speedFromMbps((uint64_t)100000));

    expect(!src.done(), "new source must not report completion");
    src._done = true;
    expect(src.done(), "completion accessor must reflect source state");
    src._done = false;

    src._send_event_pending = true;
    src._send_event_time = timeFromUs(1.0);
    src.schedule_send(eventlist.now());

    expect(src._send_event_pending, "send event should remain pending");
    expect(src._send_event_time == eventlist.now(),
           "stale send event should be replaced by the earlier send time");
    EventList::cancelPendingSourceByHandle(src, src._send_event_handle);
    src._send_event_pending = false;
    src._send_event_handle = EventList::nullHandle();

    src._cc_mode = RoceSrc::CC_DCQCN;
    src._flow_started = true;
    src._done = false;
    src._highest_sent = 0;
    src._last_acked = 0;
    src.dcqcn_on_cnp();
    expect(eventlist.doNextEvent(), "DCQCN timer must fire");
    const simtime_picosec first_timer_time = eventlist.now();
    expect(eventlist.doNextEvent(), "DCQCN timer must remain armed");
    expect(eventlist.now() > first_timer_time,
           "idle DCQCN timer must not reschedule at the current timestamp");
    return 0;
}
