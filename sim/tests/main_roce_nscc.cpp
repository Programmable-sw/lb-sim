#include "config.h"
#include <array>
#include <cmath>
#include <cstdlib>
#include <deque>
#include <iostream>
#include <list>
#include <map>
#include <ostream>
#include <set>
#include <sstream>
#include <string>
#include <tuple>
#include <vector>
#include "network.h"
#include "rocepacket.h"
#include "queue.h"
#include "eventlist.h"
#include "eth_pause_packet.h"
#include "trigger.h"
#define private public
#include "roce.h"
#undef private

static void expect(bool condition, const char* message) {
    if (!condition) {
        std::cerr << message << std::endl;
        std::exit(1);
    }
}

class AdvanceEvent : public EventSource {
public:
    explicit AdvanceEvent(EventList& events) : EventSource(events, "advance") {}
    void doNextEvent() {}
};

static void advance(EventList& events, AdvanceEvent& advance_event,
                    simtime_picosec delta) {
    events.sourceIsPending(advance_event, events.now() + delta);
    events.doNextEvent();
}

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "usage: " << argv[0]
                  << " ack_clock|quadrants|base_rtt|fast_increase|quick_adapt|reordered_sack\n";
        return 2;
    }
    const std::string scenario = argv[1];
    Packet::set_packet_size(1000);
    EventList events;
    AdvanceEvent advance_event(events);
    RoceSrc::setCongestionControl(RoceSrc::CC_NSCC);
    RoceSrc::setCcInitialWindow(16);
    RoceSrc::setCcMinWindow(1);
    RoceSrc::setCcMaxWindow(1024);
    RoceSrc::setNsccTargetQdelay(timeFromUs(5.0));
    RoceSrc::setNsccReferenceRtt(timeFromUs(12.0));
    RoceSrc src(NULL, NULL, events, speedFromMbps((uint64_t)100000));
    src._base_rtt = timeFromUs(10.0);

    if (scenario == "ack_clock") {
        src._nscc_inflight_bytes = 3000;
        src.nscc_on_ack(false, 1000, timeFromUs(11.0));
        expect(src._nscc_inflight_bytes == 2000,
               "unique ACK must remove exactly one MSS from inflight");
        expect(src._nscc_received_bytes == 1000,
               "ACK clock must count uniquely delivered bytes");
    } else if (scenario == "quadrants") {
        const double initial = src._nscc_cwnd_bytes;
        src.nscc_on_ack(false, 1000, timeFromUs(11.0));
        expect(src._nscc_cwnd_bytes > initial, "clear/low delay must increase cwnd");
        const double before_hold = src._nscc_cwnd_bytes;
        src.nscc_on_ack(true, 1000, timeFromUs(11.0));
        expect(src._nscc_cwnd_bytes == before_hold, "ECN/low delay must hold cwnd");
        advance(events, advance_event, timeFromUs(20.0));
        src._nscc_avg_qdelay = timeFromUs(10.0);
        const double before_md = src._nscc_cwnd_bytes;
        src.nscc_on_ack(true, 1000, timeFromUs(20.0));
        expect(src._nscc_cwnd_bytes < before_md, "ECN/high delay must reduce cwnd");
        const double before_fair = src._nscc_cwnd_bytes;
        src.nscc_on_ack(false, 1000, timeFromUs(20.0));
        expect(src._nscc_cwnd_bytes > before_fair, "clear/high delay must fair-increase");
    } else if (scenario == "base_rtt") {
        const double before = src._nscc_cwnd_bytes;
        src.nscc_on_ack(false, 1000, src._base_rtt);
        expect(src._nscc_cwnd_bytes > before, "base RTT must imply zero queue delay");
        expect(src._nscc_cwnd_bytes <= 1024.0 * 1000.0, "cwnd maximum violated");
    } else if (scenario == "fast_increase") {
        const double before = src._nscc_cwnd_bytes;
        for (int i = 0; i < 20; ++i)
            src.nscc_on_ack(false, 1000, timeFromUs(10.0));
        expect(src._nscc_fast_increases > 0, "low delay must enter fast increase");
        expect(src._nscc_cwnd_bytes > before, "fast increase must grow cwnd");
    } else if (scenario == "quick_adapt") {
        src._nscc_epoch_received_bytes = 4000;
        src._nscc_cwnd_bytes = 16000;
        src.nscc_quick_adapt();
        expect(src._nscc_cwnd_bytes == 4000, "quick adapt must use achieved bytes");
        expect(src._nscc_quick_adapts == 1, "quick adapt counter missing");
    } else if (scenario == "reordered_sack") {
        src._nscc_inflight_bytes = 2000;
        src.nscc_on_ack(false, 1000, timeFromUs(11.0));
        const int64_t after_unique = src._nscc_inflight_bytes;
        const uint64_t received = src._nscc_received_bytes;
        src.nscc_on_ack(false, 0, timeFromUs(11.0));
        expect(src._nscc_inflight_bytes == after_unique &&
               src._nscc_received_bytes == received,
               "reordered duplicate SACK must not double-decrement ACK clock");
    } else {
        std::cerr << "unknown scenario " << scenario << std::endl;
        return 2;
    }
    expect(std::isfinite(src._nscc_cwnd_bytes) && src._nscc_cwnd_bytes > 0,
           "NSCC cwnd must remain finite and positive");
    std::cout << "RESULT scenario=" << scenario << " pass=1\n";
    return 0;
}
