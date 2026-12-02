#include <cassert>
#include <functional>
#include "roce_nic.h"
#include "rocepacket.h"
#include "conflict_transport_audit.h"
struct ConflictSink : PacketSink {
    void receivePacket(Packet& p) { p.free(); }
    const string& nodename() { static string n="conflict-sink"; return n; }
};
struct ConflictProducer : RoceNicClient {
    EventList& events; ConflictTransportAudit audit;
    unsigned eligibilityCalls=0;
    explicit ConflictProducer(EventList& e):events(e) {}
    bool nicEligible() { ++eligibilityCalls; return false; }
    simtime_picosec nicNextTime() const { return 0; }
    bool nicSend() { return false; }
    void conflictNicState(bool pause,bool busy) { audit.transition(events.now(),(pause?4:0)|(busy?8:0)); }
};
struct ConflictAction : EventSource {
    std::function<void()> action;
    ConflictAction(EventList& e,uint64_t at,std::function<void()> f):EventSource(e,"conflict-test"),action(f) { e.sourceIsPending(*this,at); }
    void doNextEvent() { action(); }
};
int main() {
    EventList events; events.setEndtime(timeFromUs(4.0));
    RoceNicQueue q(speedFromGbps(400),events,NULL);
    ConflictProducer p(events); q.addProducer(p); ConflictSink sink;
    q.observeClient(p,true);
    PacketFlow flow(NULL); Route route; route.push_back(&q); route.push_back(&sink);
    q.receivePacket(*EthPausePacket::newpkt(5,0));
    uint64_t serialization=0;
    ConflictAction control(events,timeFromUs(1.0),[&] {
        RoceAck* ack=RoceAck::newpkt(flow,route,0,0); serialization=q.drainTime(ack); ack->sendOn();
    });
    ConflictAction resume(events,timeFromUs(3.0),[&] {q.receivePacket(*EthPausePacket::newpkt(0,0));});
    while(events.doNextEvent()) {}
    p.audit.finish(timeFromUs(4.0));
    assert(p.audit.duration(12)==serialization);
    assert(p.audit.duration(4)==timeFromUs(3.0)-serialization);
    assert(p.audit.duration(0)==timeFromUs(1.0));
    // Eligibility is invoked by real arbitration only, never audit callbacks.
    unsigned calls=p.eligibilityCalls; q.auditPendingChanged(); assert(p.eligibilityCalls==calls);
}
