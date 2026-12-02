// -*- c-basic-offset: 4; indent-tabs-mode: nil -*-
#include <cstdlib>
#include <iostream>

#include "ecn.h"
#include "eventlist.h"
#include "queue_lossless_output.h"
#include "rocepacket.h"

class TestVirtualQueue : public VirtualQueue {
public:
    TestVirtualQueue() : completed(0) {}

    void completedService(Packet& pkt) {
        completed++;
    }

    int completed;
};

class TestSink : public PacketSink {
public:
    TestSink() : received(0), saw_ecn(false), saw_header(false), _nodename("test_sink") {}

    void receivePacket(Packet& pkt) {
        received++;
        saw_ecn = (pkt.flags() & ECN_CE) != 0;
        saw_header = pkt.header_only();
        pkt.free();
    }

    const string& nodename() { return _nodename; }

    int received;
    bool saw_ecn;
    bool saw_header;
    string _nodename;
};

static void expect(bool condition, const char* message) {
    if (!condition) {
        std::cerr << message << std::endl;
        std::exit(1);
    }
}

int main() {
    EventList eventlist;
    PacketFlow flow(NULL);
    Route route;
    TestSink sink;
    route.push_back(&sink);

    LosslessOutputQueue q(speedFromMbps((uint64_t)100000), 10000,
                          eventlist, NULL, 1, 1, 1);
    TestVirtualQueue vq;

    RocePacket* pkt = RocePacket::newpkt(flow, route, 1, 1000, false, true);
    q.receivePacket(*pkt, &vq);
    q.completeService();

    expect(vq.completed == 1, "virtual queue should be notified");
    expect(sink.received == 1, "packet should leave the queue");
    expect(sink.saw_ecn, "lossless output queue should mark ECN above threshold");
    expect(q.ecn_mark_count() == 1,
           "lossless output queue should count ECN marks");

    LosslessOutputQueue trim_q(speedFromMbps((uint64_t)100000), 10000,
                               eventlist, NULL, 0, 0, 0);
    trim_q.setTrimThreshold(500);
    RocePacket* trim_pkt = RocePacket::newpkt(
        flow, route, 2, 1000, false, true);
    trim_q.receivePacket(*trim_pkt, &vq);
    trim_q.completeService();
    expect(sink.saw_header, "egress trim threshold should strip payload");
    expect(trim_q.trim_count() == 1,
           "lossless output queue should count trims");

    LosslessOutputQueue::_active_paused_classes = 0;
    LosslessOutputQueue::_peak_paused_classes = 0;
    EthPausePacket* pause = EthPausePacket::newpkt(5, 1);
    pause->setPausedClass(3);
    q.receivePacket(*pause, NULL);
    expect(LosslessOutputQueue::_active_paused_classes == 1,
           "PFC pause should expose one active paused class");
    expect(LosslessOutputQueue::_peak_paused_classes == 1,
           "PFC pause should update the peak paused-class count");
    EthPausePacket* resume = EthPausePacket::newpkt(0, 1);
    resume->setPausedClass(3);
    q.receivePacket(*resume, NULL);
    expect(LosslessOutputQueue::_active_paused_classes == 0,
           "PFC resume should clear the active paused class");

    return 0;
}
