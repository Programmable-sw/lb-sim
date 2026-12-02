#include <cstdlib>
#include <iostream>
#include "eventlist.h"
#include "queue_lossless_output.h"
#include "rocepacket.h"

struct Vq : VirtualQueue {
    int completed = 0;
    void completedService(Packet&) { ++completed; }
};
struct Sink : PacketSink {
    int data = 0, control = 0;
    string name = "startup-test";
    void receivePacket(Packet& packet) {
        if (packet.type() == ROCE) ++data; else ++control;
        packet.free();
    }
    const string& nodename() { return name; }
};
static void expect(bool ok, const char* why) {
    if (!ok) { std::cerr << "FAIL " << why << std::endl; std::exit(1); }
}
static void pause(LosslessOutputQueue& q, unsigned us) {
    EthPausePacket* p = EthPausePacket::newpkt(us, 0);
    p->setPausedClass(3); q.receivePacket(*p);
}
int main() {
    EventList events;
    events.setEndtime(timeFromUs(1.0));
    PacketFlow flow(NULL);
    Sink sink; Vq ingress; Route route; route.push_back(&sink);
    LosslessOutputQueue q(speedFromMbps((uint64_t)400000), 100000, events, NULL);
    pause(q, 5);
    q.receivePacket(*RocePacket::newpkt(flow, route, 1, 4096, false, true), &ingress);
    q.receivePacket(*RoceAck::newpkt(flow, route, 0, 0));
    q.receivePacket(*RoceAck::newpkt(flow, route, 0, 0));
    while (events.doNextEvent()) {}
    expect(sink.control == 2, "unpaused controls must start on idle nonempty paused output");
    expect(sink.data == 0, "paused data must not leak through");
    expect(ingress.completed == 0, "paused data must remain accounted");
    events.setEndtime(timeFromUs(2.0));
    pause(q, 0);
    q.receivePacket(*RoceAck::newpkt(flow, route, 0, 0));
    while (events.doNextEvent()) {}
    expect(sink.control == 3 && sink.data == 1, "resume and busy arrivals depart exactly once");
    expect(ingress.completed == 1 && q.queuesize() == 0, "queue drains with no duplicate service");
    std::cout << "PASS two-PG control startup, pause isolation, busy arrival, exact-once drain\n";
}
