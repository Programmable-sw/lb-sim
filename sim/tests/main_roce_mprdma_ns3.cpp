#include <array>
#include <map>
#include <set>
#include <sstream>
#include <vector>
#define private public
#include "roce.h"
#include "ecn.h"
#undef private
#include <cassert>
int main() {
    EventList e;
    RoceSrc::setLoadBalancing(RoceSrc::LB_MPRDMA);
    RoceSrc s(NULL, NULL, e, speedFromGbps(400));
    s.setMprdmaBaseRtt(timeFromUs(8.33));
    s._mss = 1000; s._flow_size = 100000;
    s._highest_sent = 2000; s._cc_cwnd_pkts = 8;
    s._mprdma_outstanding[1] = 7;
    s._mprdma_outstanding[1001] = 8;
    s._rtt = timeFromUs(100.0);
    Route r;
    RoceAck* a = RoceAck::newpkt(s._flow, r, 1000);
    a->set_delivered_psn(1001);
    s.update_mprdma(*a, 1);
    assert(s._mprdma_burst_deadline == timeFromUs(8.33));
    a->free();
    s._mprdma_snd_ooh = 100001;
    s._mprdma_ack_clock.clear();
    const double before_slow = s._cc_cwnd_pkts;
    a = RoceAck::newpkt(s._flow, r, 0);
    a->set_delivered_psn(1);
    s.update_mprdma(*a, 1);
    assert(s._cc_cwnd_pkts == before_slow);
    assert(s._mprdma_ack_clock.empty());
    assert(!s._mprdma_outstanding.count(1));
    a->free();
    s._mprdma_snd_ooh = 0;
    s._highest_sent = s._flow_size = 3000;
    s._cc_cwnd_pkts = 8;
    s._mprdma_outstanding[2001] = 9;
    a = RoceAck::newpkt(s._flow, r, 1000);
    a->set_delivered_psn(2001);
    s.update_mprdma(*a, 1);
    assert(s._cc_cwnd_pkts == 8); // Local NS-3 retains the application-tail window.
    a->free();
    s._mprdma_outstanding.clear(); s._mprdma_ack_clock.clear();
    s._mprdma_confirmed.clear();
    s._mprdma_outstanding[1] = 7;
    s._mprdma_outstanding[1001] = 8;
    s._mprdma_outstanding[2001] = 9;
    s._cc_cwnd_pkts = 4;
    s._highest_sent = 1000000;
    assert(s.mprdma_available_window() == 1);
    s._flow_size = 2000000;
    s._cc_mode = RoceSrc::CC_DCTCP_VARIANT;
    a = RoceAck::newpkt(s._flow, r, 0);
    a->set_delivered_psn(2001); a->set_flags(ECN_ECHO);
    s.processAck(*a);
    assert(s._cc_cwnd_pkts == 3.5 && s._mprdma_outstanding.size() == 2);
    const size_t credits = s._mprdma_ack_clock.size();
    s.processAck(*a);
    assert(s._cc_cwnd_pkts == 3.5 && s._mprdma_ack_clock.size() == credits);
    a->free();

}
