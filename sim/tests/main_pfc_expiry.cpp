// -*- c-basic-offset: 4; indent-tabs-mode: nil -*-
#include <cstdlib>
#include <iostream>
#include "switch.h"
#include "eth_pause_packet.h"

#define private public
#include "queue_lossless_input.h"
#undef private

class PauseSink : public PacketSink {
public:
    PauseSink() : pauses(0), resumes(0), _name("pause_sink") {}
    void receivePacket(Packet& pkt) {
        EthPausePacket& pause = static_cast<EthPausePacket&>(pkt);
        if (pause.sleepTime()) pauses++;
        else resumes++;
        pkt.free();
    }
    const string& nodename() { return _name; }
    int pauses;
    int resumes;
    string _name;
};

static void expect(bool condition, const char* message) {
    if (!condition) {
        std::cerr << message << std::endl;
        std::exit(1);
    }
}

int main() {
    EventList eventlist;
    Switch sw(eventlist, "test_switch");
    PauseSink upstream;
    LosslessInputQueue::_low_threshold = 1;
    LosslessInputQueue::_high_threshold = 2;
    LosslessInputQueue queue(eventlist, &upstream, &sw, false);
    const uint32_t pg = 3;
    queue.refreshPause(pg);
    queue.refreshPause(pg);
    expect(upstream.pauses == 1,
           "an active PFC interval must not send one PAUSE per packet");

    queue.pauseTimerExpired(pg);

    expect(!queue._mmu_paused[pg], "expired PFC state must clear local pause");
    expect(!queue._pause_remote[pg], "expired PFC state must clear remote pause");
    expect(upstream.resumes == 1,
           "expired PFC state must explicitly resume the modeled RNIC");
    return 0;
}
