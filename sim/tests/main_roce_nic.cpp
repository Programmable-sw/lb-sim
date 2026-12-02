#include <cassert>
#include <vector>
#include "roce_nic.h"
#include "rocepacket.h"
#include "eth_pause_packet.h"

class Sink : public PacketSink {
public:
    std::vector<packet_type> types;
    std::string name = "sink";
    void receivePacket(Packet& p) { types.push_back(p.type()); p.free(); }
    const std::string& nodename() { return name; }
};
class Producer : public RoceNicClient {
public:
    Producer(RoceNicQueue& q, Sink& s, int id, std::vector<int>& order)
        : q(q), id(id), order(order), flow(NULL) { route.push_back(&q); route.push_back(&s); }
    RoceNicQueue& q; int id, remaining = 3; std::vector<int>& order;
    Route route; PacketFlow flow;
    bool nicEligible() { return remaining > 0; }
    simtime_picosec nicNextTime() const { return 0; }
    bool nicSend() {
        --remaining; order.push_back(id);
        RocePacket* p = RocePacket::newpkt(flow, route, 1, 4096, false, false, 0);
        p->sendOn(); return true;
    }
};
int main() {
    EventList e; Sink sink; std::vector<int> order;
    RoceNicQueue q(speedFromGbps(400), e, NULL);
    Producer a(q, sink, 1, order), b(q, sink, 2, order);
    q.addProducer(a); q.addProducer(b); q.wake(e.now());
    assert(e.doNextEvent());
    assert(order.size() == 1 && q.queuesize() == 4096 + RocePacket::ACKSIZE);
    q.receivePacket(*EthPausePacket::newpkt(100, 0));
    assert(e.doNextEvent());
    assert(order.size() == 1); // PFC never pre-generates the next data packet.
    Route r; r.push_back(&q); r.push_back(&sink); PacketFlow control(NULL);
    RoceAck* ack = RoceAck::newpkt(control, r, 0, 0);
    ack->sendOn();
    assert(e.doNextEvent()); assert(e.doNextEvent());
    assert(sink.types.back() == ROCEACK); // Control bypasses paused data.
    q.receivePacket(*EthPausePacket::newpkt(0, 0));
    while (e.doNextEvent()) {}
    assert((order == std::vector<int>{1,2,1,2,1,2}));
    assert(q.queuesize() == 0 && sink.types.size() == 7);
}
