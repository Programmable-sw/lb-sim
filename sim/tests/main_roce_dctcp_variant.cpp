// -*- c-basic-offset: 4; indent-tabs-mode: nil -*-
#include "config.h"

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <string>

#define private public
#include "roce.h"
#undef private

#include "eventlist.h"
#include "ecn.h"
#include "network.h"
#include "rocepacket.h"

using namespace std;

static void expect(bool condition, const char* message) {
    if (!condition) {
        cerr << message << endl;
        exit(1);
    }
}

class DropSink : public PacketSink {
public:
    DropSink() : _name("drop") {}
    void receivePacket(Packet& pkt) { pkt.free(); }
    const string& nodename() { return _name; }
private:
    string _name;
};

int main() {
    Packet::set_packet_size(1000);
    EventList eventlist;
    DropSink drop;
    Route route;
    route.push_back(&drop);

    RoceSrc::setCongestionControl(RoceSrc::CC_DCTCP_VARIANT);
    RoceSrc::setTransportSemantics(RoceSrc::TRANSPORT_GBN);
    RoceSrc src(NULL, NULL, eventlist, speedFromMbps((uint64_t)100000));
    src._cc_cwnd_pkts = 10.0;
    src._cc_inflate_pkts = 0.0;

    RoceAck* clean = RoceAck::newpkt(src._flow, route, 0, 0);
    src.update_congestion_control_on_ack(*clean, 1.0);
    clean->free();
    expect(fabs(src._cc_cwnd_pkts - 10.1) < 1e-9,
           "clean DCTCP ACK must add 1/cwnd");
    expect(src._cc_inflate_pkts == 0.0,
           "DCTCP variant must not create hidden ACK-inflate credit");

    const double before_duplicate = src._cc_cwnd_pkts;
    RoceAck* duplicate = RoceAck::newpkt(src._flow, route, 0, 0);
    duplicate->set_duplicate_ack();
    src.update_congestion_control_on_ack(*duplicate, 0.0);
    duplicate->free();
    expect(src._cc_cwnd_pkts == before_duplicate,
           "duplicate ACK must not grow DCTCP cwnd");
    expect(src._cc_inflate_pkts == 0.0,
           "duplicate ACK must not create hidden DCTCP send credit");

    const double before_mark = src._cc_cwnd_pkts;
    RoceAck* marked = RoceAck::newpkt(src._flow, route, 0, 0);
    marked->set_flags(marked->flags() | ECN_ECHO);
    src.update_congestion_control_on_ack(*marked, 1.0);
    marked->free();
    expect(fabs(src._cc_cwnd_pkts - (before_mark - 0.5)) < 1e-9,
           "ECN DCTCP ACK must remove exactly half a packet slot");

    RoceSrc::setLoadBalancing(RoceSrc::LB_MPRDMA);
    src._flow_lb_mode = RoceSrc::LB_MPRDMA;
    src._path_entropy_size = 4;
    src._mprdma_snd_ooh = 40 * 1000 + 1;
    src._mprdma_ack_clock.clear();
    const double before_slow_path = src._cc_cwnd_pkts;
    RoceAck* slow = RoceAck::newpkt(src._flow, route, 0, 0);
    slow->set_delivered_psn(1);
    slow->set_routing_entropy(2);
    src._mprdma_outstanding[1] = 2;
    src.update_mprdma(*slow);
    slow->free();
    expect(src._mprdma_ack_clock.empty(),
           "MP-RDMA slow VP ACK must not clock a new packet");
    expect(src._cc_cwnd_pkts == before_slow_path,
           "local NS3 slow VP ACK adds no extra cwnd reduction");

    // Reproduce the steady-state multipath case: the cumulative ACK is
    // blocked by one slow packet, while an exact per-packet ACK has already
    // released one slot in the receiver-independent recovery ledger.
    RoceSrc::setTransportSemantics(RoceSrc::TRANSPORT_SACK);
    src._cc_cwnd_pkts = 8.0;
    src._highest_sent = 8 * 1000;
    src._last_acked = 0;
    src._bounded_inflight_pkts = 0;
    src._mprdma_outstanding.clear();
    src._mprdma_confirmed.clear();
    for (uint32_t i = 0; i < 8; ++i)
        src._mprdma_outstanding[i * 1000 + 1] = 12345;
    src._mprdma_snd_ooh = 0;
    src._mprdma_ack_clock.clear();
    RoceAck* normal = RoceAck::newpkt(src._flow, route, 0, 0);
    normal->set_delivered_psn(5 * 1000 + 1);
    normal->set_routing_entropy(12345);
    src.update_mprdma(*normal, 1.0);
    normal->free();
    expect(src._mprdma_outstanding.size() == 7,
           "per-packet ACK removes exactly one outstanding PSN");
    expect(src._mprdma_ack_clock.size() == 1,
           "MP-RDMA credit budget uses outstanding rather than cumulative gaps");
    expect(src._mprdma_ack_clock.front() == 12345,
           "MP-RDMA ACK clock must preserve the 16-bit VP instead of folding it to a physical path");

    RoceAck* duplicate_sack = RoceAck::newpkt(src._flow, route, 0, 0);
    duplicate_sack->set_delivered_psn(5 * 1000 + 1);
    duplicate_sack->set_routing_entropy(12345);
    src.update_mprdma(*duplicate_sack, 0.0);
    duplicate_sack->free();
    expect(src._mprdma_outstanding.size() == 7 && src._mprdma_ack_clock.size() == 1,
           "duplicate ACK cannot remove more outstanding PSNs or add credit");

    RoceAck* cumulative = RoceAck::newpkt(src._flow, route, 4 * 1000, 0);
    cumulative->set_delivered_psn(6 * 1000 + 1);
    cumulative->set_routing_entropy(12345);
    src.update_mprdma(*cumulative, 1.0);
    cumulative->free();
    expect(src._mprdma_outstanding.size() == 6,
           "cumulative gap closure does not remove PSNs without their packet ACK");
    expect(src._mprdma_ack_clock.size() == 2,
           "each packet ACK grants only the available outstanding-based budget");

    src._mprdma_ack_valid = true;
    src._mprdma_initial = 0;
    src._mprdma_ack_clock.clear();
    src._mprdma_burst_deadline = timeInf;
    expect(!src.mprdma_new_send_allowed(),
           "MP-RDMA must not immediately random-send without ACK credit");
    src._mprdma_ack_clock.push_back(12345);
    expect(src.mprdma_new_send_allowed(),
           "MP-RDMA must send when an echoed VP credit is available");

    RoceSrc::setCongestionControl(RoceSrc::CC_DCQCN);
    src._cc_mode = RoceSrc::CC_DCQCN;
    src._flow_started = true;
    src._done = false;
    src._highest_sent = 1000;
    src._last_acked = 0;
    src._dcqcn_alpha = 0.5;
    src._dcqcn_marked_since_alpha = false;
    src._dcqcn_next_alpha_update = 0;
    src._dcqcn_next_rate_increase = timeInf;
    src._dcqcn_seen_cnp = true;
    src.dcqcn_timer_hook();
    expect(src._dcqcn_alpha < 0.5,
           "DCQCN alpha timer must advance without an arriving ACK");

    src._dcqcn_alpha = 0.5;
    src._dcqcn_marked_since_alpha = false;
    src._dcqcn_seen_cnp = false;
    src._dcqcn_next_alpha_update = 0;
    src.dcqcn_on_cnp();
    expect(src._dcqcn_alpha == 1.0,
           "NS3 first CNP initializes alpha to one without cutting the rate");
    src._dcqcn_alpha = 0.5;
    src._dcqcn_next_alpha_update = eventlist.now();
    src.dcqcn_on_cnp();
    src.dcqcn_update_alpha_timer();
    const double expected_marked_alpha =
        (1.0 - RoceSrc::_dcqcn_g) * 0.5 + RoceSrc::_dcqcn_g;
    expect(fabs(src._dcqcn_alpha - expected_marked_alpha) < 1e-12,
           "DCQCN alpha timer must incorporate the interval CNP mark");

    cout << "DCTCP variant semantics passed" << endl;
    return 0;
}
