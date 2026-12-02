#include "config.h"
#include <array>
#include <cmath>
#include <iostream>
#include <list>
#include <map>
#include <set>
#include <sstream>
#include <vector>
#define private public
#include "roce.h"
#undef private
#include "mrc_nscc.h"
static void expect(bool ok, const char* why) {
    if (!ok) { std::cerr << why << std::endl; std::exit(1); }
}
class Advance : public EventSource {
public:
    Advance(EventList& e) : EventSource(e, "nscc_test_advance") {}
    void doNextEvent() {}
};
class Drop : public PacketSink {
public:
    void receivePacket(Packet& p) { p.free(); }
    const std::string& nodename() { static std::string n("nscc_test_drop"); return n; }
};
int main() {
    Packet::set_packet_size(4096);
    EventList e;
    RoceSrc::setLoadBalancing(RoceSrc::LB_MRC);
    RoceSrc::setCongestionControl(RoceSrc::CC_NSCC);
    RoceSrc::setCcInitialWindow(16);
    RoceSrc::setCcMaxWindow(0);
    RoceSrc src(NULL, NULL, e, speedFromGbps(400));
    src._base_rtt = timeFromUs(7.0);
    MrcNscc reference;
    reference.configure(timeFromUs(7.0), speedFromGbps(400), timeFromUs(5.0),
                        4096, 16*4096, 0, 4096+RocePacket::ACKSIZE);
    for (unsigned i = 0; i < 30; ++i) {
        const bool marked = i >= 20;
        const auto rtt = timeFromUs(i < 10 ? 8.0 : 700.0);
        reference.onAck(0, marked, 4096, rtt, 0);
        src.nscc_on_ack(marked, 4096, rtt);
        expect(std::abs(reference.cwndBytes()-src._nscc_cwnd_bytes) < 1e-8,
               "MRC NSCC adapter differs from pinned reference formulas");
    }
    const double window = src._nscc_cwnd_bytes;
    src.nscc_on_ack(false, 0, timeFromUs(100000.0));
    expect(window == src._nscc_cwnd_bytes, "duplicate ACK increased MRC window");
    // Exercise real timed transport entry points, not just the CC adapter.
    RoceSrc::setTransportSemantics(RoceSrc::TRANSPORT_SACK);
    RoceSrc::setReceiveMode(RoceSrc::RX_SP_RETX_QUEUE);
    RoceSrc timed(NULL, NULL, e, speedFromGbps(400));
    timed._flow_started = true; timed._state_send = RoceSrc::PAUSED;
    timed._flow_size = 10*4096; timed._highest_sent = 3*4096;
    timed.init_mrc_paths(8);
    for (unsigned p = 0; p < 3; ++p) timed.bounded_note_new_send(1+p*4096);
    MrcNscc expected;
    expected.configure(timeFromUs(7.0), speedFromGbps(400), timeFromUs(5.0),
                       4096, 16*4096, 0, 4160);
    Drop drop; Route route; route.push_back(&drop);
    Advance advance(e); e.sourceIsPending(advance, timeFromUs(8.0)); e.doNextEvent();
    RoceAck* ack = RoceAck::newpkt(timed._flow, route, 0);
    ack->set_delivered_psn(4097); ack->set_ts(0);
    expected.onAck(e.now(), false, 4096, e.now(), 2*4096);
    timed.processAck(*ack); ack->free();
    expect(timed._nscc_received_bytes == 4096 && timed._nscc_inflight_bytes == 8192,
           "timed selective ACK adapter accounting failed");
    e.sourceIsPending(advance, timeFromUs(20.0)); e.doNextEvent();
    RoceNack* nack = RoceNack::newpkt(timed._flow, route, 0, 7,
                                    1ULL<<2, 0, true, 0, 1, 3, 64);
    nack->set_reason(RoceNack::TRIM); nack->set_missing_psn(1); nack->set_attempt_id(0);
    expected.onLoss(e.now(), 4096, 0, 4096);
    timed.processNack(*nack); nack->free();
    expect(timed._nscc_received_bytes == expected.receivedBytes() &&
           timed._nscc_inflight_bytes == 0 &&
           std::abs(timed._nscc_cwnd_bytes-expected.cwndBytes()) < 1e-8 &&
           timed._nscc_epoch_received_bytes == expected.epoch().achievedBytes,
           "timed SACK/TRIM feedback did not preserve unique goodput and QA ordering");
    std::cout << "RESULT mrc_nscc_adapter pass=1\n";
}
