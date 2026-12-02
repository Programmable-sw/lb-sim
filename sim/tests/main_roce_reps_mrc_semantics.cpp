// -*- c-basic-offset: 4; indent-tabs-mode: nil -*-
#include <cstdlib>
#include <iostream>
#include <sstream>
#include <vector>

#define private public
#include "roce.h"
#undef private

#include "ecn.h"
#include "eventlist.h"
#include "network.h"
#include "rocepacket.h"

class DropSink : public PacketSink {
public:
    DropSink() : _name("drop_sink") {}
    void receivePacket(Packet& pkt) { pkt.free(); }
    const string& nodename() { return _name; }
private:
    string _name;
};

static void expect(bool condition, const char* message) {
    if (!condition) {
        std::cerr << message << std::endl;
        std::exit(1);
    }
}

static EventList& test_eventlist() {
    static EventList eventlist;
    return eventlist;
}

static RoceAck* make_ack(PacketFlow& flow, Route& route,
                         RocePacket::seq_t ackno, uint32_t pathid,
                         uint32_t flags = 0) {
    RoceAck* ack = RoceAck::newpkt(flow, route, ackno, 7);
    ack->set_pathid(pathid);
    ack->set_flags(flags);
    return ack;
}

static void test_reps_clean_ack_recycling() {
    DropSink drop;
    Route route;
    route.push_back(&drop);

    RoceSrc::setLoadBalancing(RoceSrc::LB_REPS);
    RoceSrc::setPathEntropySize(16);
    RoceSrc::setRepsBufferSize(4);
    RoceSrc::setRepsWarmupPkts(0);

    RoceSrc src(NULL, NULL, test_eventlist(),
                speedFromMbps((uint64_t)100000));
    src.set_flowid(11);
    src._flow_started = true;
    src.reset_reps_buffer();
    const double cwnd = src._cc_cwnd_pkts;
    const uint64_t inflight = src._bounded_inflight_pkts;
    const simtime_picosec spacing = src._packet_spacing;
    const linkspeed_bps bitrate = src.bitrate();

    RoceAck* clean_a = make_ack(src._flow, route, 1000, 3);
    src.update_reps(*clean_a);
    clean_a->free();
    RoceAck* ecn_b = make_ack(src._flow, route, 2000, 5, ECN_ECHO);
    src.update_reps(*ecn_b);
    ecn_b->free();
    RoceAck* clean_c = make_ack(src._flow, route, 3000, 7);
    src.update_reps(*clean_c);
    clean_c->free();

    src.choose_path(Packet::PRIO_LO, false);
    expect(src._reps_selected_ev == 3,
           "REPS should consume the oldest clean cached EV first");
    src.choose_path(Packet::PRIO_LO, false);
    expect(src._reps_selected_ev == 7,
           "REPS should not cache an ECN-marked EV");
    expect(src._reps_cached_sends == 2,
           "REPS cached-send counter should include both clean ACKs");
    expect(src._cc_cwnd_pkts == cwnd && src._bounded_inflight_pkts == inflight &&
               src._packet_spacing == spacing && src.bitrate() == bitrate,
           "author REPS feedback and selection must not mutate CC or transport state");
}

static void test_rr_and_healthy_mrc_share_the_64_path_rotation() {
    RoceSrc::setPathEntropySize(64);
    RoceSrc rr(NULL, NULL, test_eventlist(),
               speedFromMbps((uint64_t)100000));
    RoceSrc mrc(NULL, NULL, test_eventlist(),
                speedFromMbps((uint64_t)100000));
    rr.set_src(7);
    rr.set_dst(199);
    rr.set_flowid(1701);
    rr._flow_started = true;
    mrc.set_src(7);
    mrc.set_dst(199);
    mrc.set_flowid(1701);
    mrc._flow_started = true;

    for (uint32_t i = 0; i < 64; ++i) {
        const uint32_t rr_path = rr.choose_rr_path(64);
        const RoceSrc::MrcChoice mrc_choice = mrc.choose_mrc_ev(64);
        expect(rr_path == mrc_choice.physical_path,
               "healthy MRC and RR should traverse the same shuffled paths");
    }
}

static void test_reps_freezes_only_after_loss_outside_warmup() {
    DropSink drop;
    Route route;
    route.push_back(&drop);
    RoceSrc::setLoadBalancing(RoceSrc::LB_REPS);
    RoceSrc::setPathEntropySize(8);
    RoceSrc::setRepsBufferSize(4);
    RoceSrc::setRepsWarmupPkts(4);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    src._flow_started = true;
    src.reset_reps_buffer();

    RoceNack* ooo = RoceNack::newpkt(src._flow, route, 1000);
    ooo->set_reason(RoceNack::OOO);
    src.processNack(*ooo);
    ooo->free();
    expect(!src._reps_lb->buffer.isFrozenMode(), "OOO NACK must not enter REPS freezing");

    RoceNack* loss = RoceNack::newpkt(src._flow, route, 2000);
    loss->set_reason(RoceNack::LOSS);
    src.processNack(*loss);
    loss->free();
    expect(!src._reps_lb->buffer.isFrozenMode(),
           "author REPS does not freeze on a NACK; RTO is its failure signal");

    src._reps_lb->buffer.setFrozenMode(false);
    src._reps_lb->buffer.explore_counter = 0;
    RoceNack* trim = RoceNack::newpkt(src._flow, route, 2500);
    trim->set_reason(RoceNack::TRIM);
    src.processNack(*trim);
    trim->free();
    expect(!src._reps_lb->buffer.isFrozenMode(),
           "congestion trim must not enter REPS failure freezing");

    RoceNack* post_warmup_loss = RoceNack::newpkt(src._flow, route, 3000);
    post_warmup_loss->set_reason(RoceNack::LOSS);
    src.processNack(*post_warmup_loss);
    post_warmup_loss->free();
    src.detect_reps_failure(); // author RTO callback, distinct from PATH_NACK
    expect(src._reps_lb->buffer.isFrozenMode(), "loss after warmup should enter REPS freezing");
    expect(src._reps_lb->buffer.can_exit_frozen_mode ==
               test_eventlist().now() + timeFromUs(10000.0),
           "REPS freezing timeout must match the 10 ms artifact default");
}

static void test_receiver_overflow_is_transport_only() {
    DropSink drop;
    Route route;
    route.push_back(&drop);

    RoceSrc::setLoadBalancing(RoceSrc::LB_REPS);
    RoceSrc::setTransportSemantics(RoceSrc::TRANSPORT_SACK);
    RoceSrc::setReceiveMode(RoceSrc::RX_SP_RETX_QUEUE);
    RoceSrc::setRepsWarmupPkts(0);
    RoceSrc src(NULL, NULL, test_eventlist(),
                speedFromMbps((uint64_t)100000));
    src._flow_started = true;
    src._mss = 1000;
    src._highest_sent = 70000;
    src._state_send = RoceSrc::PAUSED;
    src._cc_cwnd_pkts = 32.0;
    src.bounded_note_new_send(65001);

    RoceNack* overflow = RoceNack::newpkt(src._flow, route, 0);
    overflow->set_reason(RoceNack::OVERFLOW);
    overflow->set_missing_psn(65001);
    src.processNack(*overflow);
    overflow->free();

    expect(!src._reps_lb->buffer.isFrozenMode(),
           "receiver overflow must not enter REPS freezing");
    expect(src._cc_cwnd_pkts == 32.0,
           "receiver overflow must not reduce the congestion window");
    expect(src._rtx_queue._seqs.count(65001) == 1,
           "receiver overflow must queue the exact rejected PSN");

    RoceSrc::setLoadBalancing(RoceSrc::LB_MRC);
    RoceSrc mrc(NULL, NULL, test_eventlist(),
                speedFromMbps((uint64_t)100000));
    mrc._flow_started = true;
    mrc._mss = 1000;
    mrc._highest_sent = 70000;
    mrc._state_send = RoceSrc::PAUSED;
    mrc.bounded_note_new_send(65001);
    RoceNack* mrc_overflow = RoceNack::newpkt(mrc._flow, route, 0);
    mrc_overflow->set_reason(RoceNack::OVERFLOW);
    mrc_overflow->set_missing_psn(65001);
    mrc.processNack(*mrc_overflow);
    mrc_overflow->free();
    expect(mrc._mrc_nack_loss_fail_events == 0,
           "receiver overflow must not mark an MRC path failed");
}

static void test_reps_diagnostics_keep_full_entropy() {
    RoceSrc::setLoadBalancing(RoceSrc::LB_REPS);
    RoceSrc::setPathEntropySize(8);
    RoceSrc::setRepsWarmupPkts(0);
    RoceSrc src(NULL, NULL, test_eventlist(),
                speedFromMbps((uint64_t)100000));
    src._flow_started = true;
    src._reps_lb->buffer.add(0x1234);
    src._reps_lb->buffer.explore_counter = 0;

    const uint32_t path = src.choose_path(Packet::PRIO_LO, false);
    expect(path == (0x1234u % 8),
           "REPS should map entropy to a physical path placeholder");
    expect(src._diag_selected_ev_hist.count(0x1234) == 1,
           "REPS diagnostics must retain the full 16-bit entropy value");
}

static void test_mprdma_does_not_prune_without_delivered_psn() {
    DropSink drop;
    Route route;
    route.push_back(&drop);
    RoceSrc::setLoadBalancing(RoceSrc::LB_MPRDMA);
    RoceSrc::setPathEntropySize(8);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    src._flow_started = true;
    src._mss = 1000;
    const double before = src._cc_cwnd_pkts;
    RoceAck* ack = make_ack(src._flow, route, 100000, 3);
    src.update_mprdma(*ack);
    ack->free();
    expect(src._cc_cwnd_pkts == before,
           "cumulative ACK without delivered PSN must not penalize an MPRDMA VP");
}


static void test_reps_rtt_failure_guard() {
    RoceSrc::setLoadBalancing(RoceSrc::LB_REPS);
    RoceSrc::setRepsTrimmingEnabled(false);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    src._mprdma_base_rtt = timeFromUs(7.0);
    src._reps_rto_max_rtt = timeFromUs(12.0);
    src.detect_reps_failure();
    expect(!src._reps_lb->buffer.isFrozenMode(), "congested RTT must not indicate path failure");
    src._reps_rto_max_rtt = timeFromUs(7.0);
    src.detect_reps_failure();
    expect(src._reps_lb->buffer.isFrozenMode(), "low RTT timeout may indicate path failure");
}

static void test_reps_rotation() {
    DropSink drop; Route route; route.push_back(&drop);
    RoceSrc::setLoadBalancing(RoceSrc::LB_REPS);
    RoceSrc::setRepsBufferSize(4); RoceSrc::setRepsWarmupPkts(0);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    for (uint32_t ev = 1; ev <= 2; ++ev) {
        RoceAck* ack = make_ack(src._flow, route, 1000, ev);
        src.update_reps(*ack); ack->free();
    }
    src._reps_lb->buffer.setFrozenMode(true);
    expect(src.choose_path(Packet::PRIO_LO, false) == 1, "consume oldest");
    expect(src.choose_path(Packet::PRIO_LO, false) == 2, "consume next");
    for (int i = 0; i < 8; ++i)
        expect(src.choose_path(Packet::PRIO_LO, false) == (uint32_t)(1 + i % 2),
               "freeze must rotate learned EVs, skipping unwritten slots");
    RoceAck* ack = make_ack(src._flow, route, 2000, 3);
    src.update_reps(*ack); ack->free();
    expect(src.choose_path(Packet::PRIO_LO, false) == 1, "author frozen cursor remains at oldest slot");
    expect(src.choose_path(Packet::PRIO_LO, false) == 2, "author frozen cursor advances");
    expect(src.choose_path(Packet::PRIO_LO, false) == 3, "author frozen cursor reaches newly cached slot");
}

static void test_reps_expiry(bool marked) {
    DropSink drop; Route route; route.push_back(&drop);
    RoceSrc::setLoadBalancing(RoceSrc::LB_REPS);
    RoceSrc::setRepsWarmupPkts(16);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    src._cc_cwnd_pkts = 5.75;
    src._reps_lb->buffer.explore_counter = 0;
    src._reps_lb->buffer.setFrozenMode(true);
    src._reps_lb->buffer.can_exit_frozen_mode = 1;
    // Advance the test clock without scheduling a live transport.
    EventList::_lasteventtime = 2;
    RoceAck* ack = make_ack(src._flow, route, 1000, 3, marked ? ECN_ECHO : 0);
    src.update_reps(*ack); ack->free();
    if (marked) {
        expect(!src._reps_lb->buffer.isFrozenMode(), "author expiry also applies to ECN feedback");
        expect(src._reps_lb->buffer.explore_counter == 16, "author expiry uses BDP/wire-MTU exploration");
    } else {
        expect(!src._reps_lb->buffer.isFrozenMode(), "clean ACK after deadline exits freeze");
        expect(src._reps_lb->buffer.explore_counter == 16, "author freeze exit explores BDP/wire-MTU, not cwnd");
    }
}

static void test_reps_no_rearm() {
    DropSink drop; Route route; route.push_back(&drop);
    RoceSrc::setLoadBalancing(RoceSrc::LB_REPS);
    RoceSrc::setRepsWarmupPkts(0);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    src._reps_lb->buffer.setFrozenMode(true); src._reps_lb->buffer.can_exit_frozen_mode = 123;
    RoceNack* nack = RoceNack::newpkt(src._flow, route, 1000);
    nack->set_reason(RoceNack::LOSS);
    src.processNack(*nack); nack->free();
    expect(src._reps_lb->buffer.can_exit_frozen_mode == 123, "repeated failure must not postpone freeze expiry");
}

static void test_mprdma_psn() {
    DropSink drop; Route route; route.push_back(&drop);
    RoceSrc::setLoadBalancing(RoceSrc::LB_MPRDMA);
    RoceSrc::setPathEntropySize(8);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    src._mss = 1000;
    src._cc_cwnd_pkts = 8;
    RoceAck* ack = make_ack(src._flow, route, 1000000, 3);
    src.update_mprdma(*ack); ack->free();
    expect(src._mprdma_snd_ooh == 0, "cumulative ACK cannot advance highest SACK PSN");
    ack = make_ack(src._flow, route, 0, 3);
    src._mprdma_outstanding[100001] = 3;
    ack->set_delivered_psn(100001); src.update_mprdma(*ack); ack->free();
    const double before_slow = src._cc_cwnd_pkts;
    const size_t credits_before_slow = src._mprdma_ack_clock.size();
    ack = make_ack(src._flow, route, 1000000, 4);
    src._mprdma_outstanding[1001] = 4;
    ack->set_delivered_psn(1001); src.update_mprdma(*ack); ack->free();
    expect(src._cc_cwnd_pkts == before_slow,
           "NS3 slow delivered PSN only discards the routing credit");
    expect(src._mprdma_ack_clock.size() == credits_before_slow,
           "slow delivered PSN must not grant an ACK-clock credit");
    expect(!src._mprdma_outstanding.count(1001),
           "slow delivered ACK still removes its outstanding packet");
    const double before_cumulative_only = src._cc_cwnd_pkts;
    const size_t credits_before_cumulative_only = src._mprdma_ack_clock.size();
    ack = make_ack(src._flow, route, 0, 5);
    src.update_mprdma(*ack); ack->free();
    expect(src._cc_cwnd_pkts == before_cumulative_only,
           "cumulative ACK without delivered PSN must not penalize a VP");
    expect(src._mprdma_ack_clock.size() == credits_before_cumulative_only,
           "ACK without per-packet delivery does not grant routing credits");
}



static void test_reps_rto() {
    RoceSrc::setLoadBalancing(RoceSrc::LB_REPS);
    RoceSrc::setTransportSemantics(RoceSrc::TRANSPORT_GBN);
    RoceSrc::setRepsWarmupPkts(0);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    src._flow_started = true; src._done = false;
    src._highest_sent = 1000; src._last_acked = 0;
    src._rtx_timeout = 1; src._state_send = RoceSrc::PAUSED;
    src.rtx_timer_hook(2, 1);
    expect(src._reps_lb->buffer.isFrozenMode(), "expired RTO must trigger REPS failure detection");
}

class AckCapture : public PacketSink {
public:
    RoceAck* ack = NULL;
    string name = "ack capture";
    void receivePacket(Packet& pkt) { ack = static_cast<RoceAck*>(&pkt); }
    const string& nodename() { return name; }
};

static void test_mprdma_receiver_feedback() {
    RoceSrc::setLoadBalancing(RoceSrc::LB_MPRDMA);
    RoceSrc::setTransportSemantics(RoceSrc::TRANSPORT_GBN);
    RoceSrc::setPathEntropySize(8);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    RoceSink sink;
    AckCapture capture; Route route; route.push_back(&capture);
    sink.connect(src, &route);
    src._mprdma_snd_ooh = 100001;
    for (int retransmit = 0; retransmit < 2; ++retransmit) {
        src._mprdma_outstanding[1001] = 3;
        src._mprdma_confirmed.erase(1001);
        RocePacket* packet = RocePacket::newpkt(src._flow, 1001, 1000, retransmit, false);
        packet->set_pathid(3);
        sink.send_ack(*packet, 0, false, false);
        packet->free();
        expect(capture.ack && capture.ack->has_delivered_psn(), "legacy MPRDMA ACK must carry triggering packet PSN");
        expect(capture.ack->delivered_psn() == 1001 && capture.ack->pathid() == 3,
               "receiver must pair packet PSN with its VP");
        const double before = src._cc_cwnd_pkts;
        const size_t credits_before = src._mprdma_ack_clock.size();
        src.update_mprdma(*capture.ack);
        if (retransmit) {
            expect(src._cc_cwnd_pkts == before,
                   "ReTx ACK must treat its VP as good");
            expect(src._mprdma_ack_clock.size() > credits_before,
                   "ReTx ACK must be eligible to clock a packet");
        } else {
            expect(src._cc_cwnd_pkts == before,
                   "late original packet does not add NS3 cwnd penalty");
            expect(src._mprdma_ack_clock.size() == credits_before,
                   "late original packet must not clock a packet");
        }
        capture.ack->free(); capture.ack = NULL;
    }
}

static void test_mprdma_retransmission_uses_ack_credit() {
    DropSink drop; Route route; route.push_back(&drop);
    RoceSrc::setLoadBalancing(RoceSrc::LB_MPRDMA);
    RoceSrc::setTransportSemantics(RoceSrc::TRANSPORT_GBN);
    RoceSrc::setReceiveMode(RoceSrc::RX_SP_RETX_QUEUE);
    RoceSrc::setPathEntropySize(8);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    src._route = &route;
    src._flow_started = true;
    src._mss = 1000;
    src._flow_size = 2000;
    src._highest_sent = 1000;
    src._mprdma_ack_valid = true;
    src._mprdma_burst_deadline = timeInf;
    src._rtx_queue.insert(1);
    src._mprdma_outstanding[1] = 777;
    src._mprdma_ack_clock.push_back(12345);
    expect(src.send_packet(),
           "NS3 selective retransmission bypasses the ACK credit gate");
    expect(src._mprdma_ack_clock.size() == 1,
           "NS3 retransmission preserves new-data ACK credits");
    expect(src._mprdma_selected_vp == 777,
           "NS3 retransmission reuses outstanding packet's original VP");
}

static void test_mprdma_rto_retransmission_can_restart_without_credit() {
    DropSink drop; Route route; route.push_back(&drop);
    RoceSrc::setLoadBalancing(RoceSrc::LB_MPRDMA);
    RoceSrc::setTransportSemantics(RoceSrc::TRANSPORT_GBN);
    RoceSrc::setReceiveMode(RoceSrc::RX_SP_RETX_QUEUE);
    RoceSrc::setPathEntropySize(8);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    src._route = &route;
    src._flow_started = true;
    src._mss = 1000;
    src._flow_size = 2000;
    src._highest_sent = 1000;
    src._mprdma_ack_valid = true;
    src._mprdma_burst_deadline = timeInf;
    src._mprdma_timeout_recovery = true;
    src._rtx_queue.insert(1);

    expect(src.send_packet(),
           "MP-RDMA RTO recovery must restart without an ACK credit");
    expect(src._mprdma_selected_vp < (1u << 16),
           "MP-RDMA RTO recovery must choose a valid fresh VP");
}

static void test_mprdma_use_it_or_lose_it() {
    DropSink drop; Route route; route.push_back(&drop);
    RoceSrc::setLoadBalancing(RoceSrc::LB_MPRDMA);
    RoceSrc src(NULL, NULL, test_eventlist(), speedFromMbps((uint64_t)100000));
    src._flow_started = true;
    src._mss = 1000;
    src._flow_size = 3000;
    src._highest_sent = 3000;
    src._cc_cwnd_pkts = 8;

    RoceAck* app_limited = make_ack(src._flow, route, 1000, 9);
    src._mprdma_outstanding[1001] = 9;
    app_limited->set_delivered_psn(1001);
    src.update_mprdma(*app_limited, 1.0);
    app_limited->free();
    expect(src._cc_cwnd_pkts == 8,
           "NS3 application tail does not reduce cwnd");
    expect(src._mprdma_ack_clock.size() == 2,
           "NS3 application tail retains up to two budgeted credits");

    const double before_duplicate = src._cc_cwnd_pkts;
    RoceAck* duplicate = make_ack(src._flow, route, 1000, 9);
    duplicate->set_delivered_psn(1001);
    src.update_mprdma(*duplicate, 0.0);
    duplicate->free();
    expect(src._cc_cwnd_pkts == before_duplicate,
           "duplicate ACK must not trigger use-it-or-lose-it");

    const double before_terminal = src._cc_cwnd_pkts;
    RoceAck* terminal = make_ack(src._flow, route, 3000, 9);
    src._mprdma_outstanding[2001] = 9;
    terminal->set_delivered_psn(2001);
    src.update_mprdma(*terminal, 1.0);
    terminal->free();
    expect(src._cc_cwnd_pkts == before_terminal,
           "terminal completion ACK must not trigger use-it-or-lose-it");
}

int main(int argc, char** argv) {
    Packet::set_packet_size(1000);
    if (argc > 1) {
        string test(argv[1]);
        if (test == "rto") test_reps_rto();
        else if (test == "rtt_guard") test_reps_rtt_failure_guard();
        else if (test == "receiver") test_mprdma_receiver_feedback();
        else if (test == "rotation") test_reps_rotation();
        else if (test == "expiry") test_reps_expiry(false);
        else if (test == "ecn_expiry") test_reps_expiry(true);
        else if (test == "no_rearm") test_reps_no_rearm();
        else if (test == "mpr_psn") test_mprdma_psn();
        else if (test == "mpr_retx_credit") test_mprdma_retransmission_uses_ack_credit();
        else if (test == "mpr_rto_fallback") test_mprdma_rto_retransmission_can_restart_without_credit();
        else if (test == "mpr_use_lose") test_mprdma_use_it_or_lose_it();
        else return 2;
        return 0;
    }
    test_reps_clean_ack_recycling();
    test_rr_and_healthy_mrc_share_the_64_path_rotation();
    test_reps_freezes_only_after_loss_outside_warmup();
    test_receiver_overflow_is_transport_only();
    test_reps_diagnostics_keep_full_entropy();
    test_mprdma_does_not_prune_without_delivered_psn();
    return 0;
}
