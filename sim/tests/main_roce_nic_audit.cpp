#include <cassert>
#include <functional>
#include <iostream>
#include "roce_nic.h"
#include "rocepacket.h"
struct Sink : PacketSink {
    string name="audit-sink";
    unsigned controls=0;
    void receivePacket(Packet& p) {++controls;p.free();}
    const string& nodename() {return name;}
};
struct Producer : RoceNicClient {
    bool pending=true;
    bool nicEligible() {return false;}
    simtime_picosec nicNextTime() const {return 0;}
    bool nicSend() {return false;}
    bool nicAuditPending() const {return pending;}
};
struct Action : EventSource {
    std::function<void()> action;
    Action(EventList& events,simtime_picosec at,std::function<void()> f):EventSource(events,"audit-test"),action(f) {
        events.sourceIsPending(*this,at);
    }
    void doNextEvent() {action();}
};
int main() {
    assert(FabricAudit::enabled());
    EventList events;events.setEndtime(timeFromUs(4.0));
    RoceNicQueue q(speedFromGbps(400),events,NULL);q.setName("SRC0->LS0(0)");
    Producer producer;q.addProducer(producer);Sink sink;
    PacketFlow flow(NULL);Route route;route.push_back(&q);route.push_back(&sink);
    q.receivePacket(*EthPausePacket::newpkt(5,0));
    uint64_t serialization=0;
    Action control(events,timeFromUs(1.0),[&] {
        RoceAck* p=RoceAck::newpkt(flow,route,0,0);serialization=q.drainTime(p);p->sendOn();
    });
    Action clear(events,timeFromUs(2.0),[&] {producer.pending=false;q.auditPendingChanged();});
    Action retry(events,timeFromUs(2.5),[&] {producer.pending=true;q.auditPendingChanged();});
    Action resume(events,timeFromUs(3.0),[&] {q.receivePacket(*EthPausePacket::newpkt(0,0));});
    while(events.doNextEvent()) {}
    auto& p=FabricAudit::instance().ports[&q].pg[3];
    assert(p.paused_ps==timeFromUs(3.0));
    assert(p.blocked_ps==timeFromUs(2.5));
    assert(p.idle_blocked_ps==timeFromUs(2.5)-serialization);
    assert(sink.controls==1);
    std::cout<<"PASS NIC control serialization excluded from idle-blocked; pending changes observed while paused\n";
}
