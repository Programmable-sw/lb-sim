#include <cstdlib>
#include <iostream>
#include <set>
#include "eventlist.h"
#include "datacenter/fat_tree_topology.h"
#include "datacenter/fat_tree_switch.h"
#include "tcppacket.h"
#include "sglbpacket.h"
#include "eth_pause_packet.h"

static void expect(bool ok, const char* message) {
    if (!ok) { std::cerr << "FAIL: " << message << '\n'; std::exit(1); }
}
class DropSink : public PacketSink {
    std::string name = "glb_expiry_drop";
public:
    void receivePacket(Packet& p) { p.free(); }
    const std::string& nodename() { return name; }
};
class LoseLaterGcn : public PacketSink {
    PacketSink* receiver;
    std::string name = "glb_expiry_loss_filter";
public:
    bool drop = false;
    uint32_t dropped = 0;
    LoseLaterGcn(PacketSink* sink) : receiver(sink) {}
    void receivePacket(Packet& p) {
        if (drop && p.type() == SGLB_GCN) { ++dropped; p.free(); }
        else receiver->receivePacket(p);
    }
    const std::string& nodename() { return name; }
};
class Deadline : public EventSource {
public:
    Deadline(EventList& e) : EventSource(e, "glb_expiry_deadline") {}
    void doNextEvent() {}
};
static void advance(EventList& events, double us) {
    Deadline deadline(events);
    const simtime_picosec until = timeFromUs(us);
    events.sourceIsPending(deadline, until);
    while (events.now() < until && events.doNextEvent()) {}
}
int main(int argc, char** argv) {
    const double interval=argc>2?std::atof(argv[2]):15.0;
    const double lease=argc>3?std::atof(argv[3]):30.0;
    const bool renew=argc>1&&std::string(argv[1])!="expiry";
    FatTreeSwitch::_paper_sglb_gcn_interval=timeFromUs(interval);
    FatTreeSwitch::_paper_sglb_remote_lease=timeFromUs(lease);
    srandom(29);
    EventList events;
    FatTreeTopology::set_tiers(2);
    FatTreeTopology::set_two_tier_leaf_spine_radix(8);
    FatTreeSwitch::_strategy = FatTreeSwitch::PAPER_SGLB;
    FatTreeTopology topology(16, speedFromMbps((uint64_t)100000), 100000,
        NULL, &events, NULL, renew ? ECN : COMPOSITE_ECN_LB,
        timeFromUs(1.0), timeFromUs(1.0));
    FatTreeSwitch* leaf = dynamic_cast<FatTreeSwitch*>(topology.switches_lp[0]);
    BaseQueue* control_output = topology.queues_nup_nlp[7][0][0];
    PacketSink* receiver = control_output->getRemoteEndpoint();
    LoseLaterGcn filter(receiver);
    // Capture a GCN-only test route; restore the topology's normal endpoint.
    control_output->setRemoteEndpoint(&filter);
    FatTreeSwitch::initialize_paper_sglb(&topology, timeFromUs(1.0));
    control_output->setRemoteEndpoint(receiver);
    DropSink sink; Route data_route; data_route.push_back(&sink);
    Route empty; PacketFlow flow(NULL); flow.set_flowid(301);
    advance(events, 5.0);
    BaseQueue* data_output = topology.queues_nup_nlp[7][1][0];
    if (renew) data_output->receivePacket(*EthPausePacket::newpkt(1, 0));
    for (int i = 0; i < 80; ++i)
        data_output->receivePacket(*TcpPacket::newpkt(flow, data_route, i + 1, 1000));
    advance(events, 8.5);
    FatTreeSwitch::PaperSglbRemoteState congestion;
    expect(leaf->paper_sglb_remote_state(7, 1, congestion) && congestion.remote_queue > 0.4,
           "loss test must first receive a real congested profile");
    expect(FatTreeSwitch::paper_sglb_remote_fresh(congestion,congestion.generated_at+timeFromUs(lease)),
           "generated-time lease includes its exact boundary");
    expect(!FatTreeSwitch::paper_sglb_remote_fresh(congestion,congestion.generated_at+timeFromUs(lease)+1),
           "generated-time lease expires one picosecond after boundary");
    FatTreeSwitch::PaperSglbRemoteState version_test=congestion;
    expect(!FatTreeSwitch::paper_sglb_accept_gcn(version_test,true,0,0,0,0,congestion.version-1,
               congestion.received_at+1,congestion.generated_at),"old version must not overwrite newer state");
    if (renew) {
        advance(events, 5.0+2*interval+10);
        FatTreeSwitch::PaperSglbRemoteState renewed;
        expect(leaf->paper_sglb_remote_state(7, 1, renewed) &&
               renewed.version == congestion.version + 2 &&
               renewed.generated_at >= timeFromUs(5.0+2*interval) &&
               FatTreeSwitch::paper_sglb_remote_fresh(renewed, events.now()),
               "unchanged active congestion must renew its finite lease at the 15us cadence");
        data_output->receivePacket(*EthPausePacket::newpkt(0, 0));
        advance(events, 5.0+5*interval+100);
        expect(!events.doNextEvent(), "lease renewal must stop once active congestion drains");
        FatTreeSwitch::PaperSglbRemoteState recovered;
        expect(leaf->paper_sglb_remote_state(7,1,recovered) && recovered.version>renewed.version && recovered.remote_queue==0,
               "a real healthy recovery GCN must arrive after queue drain");
        std::cout << "paper SGLB active-profile lease renewal test passed\n";
        return 0;
    }
    filter.drop = true;
    const double finished=std::max(100.0,lease+50.0);
    advance(events, finished);
    expect(filter.dropped > 0, "test must lose subsequent healthy GCNs");
    expect(!events.doNextEvent(), "GLB must naturally quiesce even when healthy GCNs are lost");
    FatTreeSwitch::PaperSglbRemoteState expired;
    expect(leaf->paper_sglb_remote_state(7, 1, expired) &&
           expired.version == congestion.version &&
           !FatTreeSwitch::paper_sglb_remote_fresh(expired, events.now()),
           "lost feedback must leave an explicitly expired snapshot with its watermark intact");
    std::set<PacketSink*> exits;
    for (int i = 0; i < 512; ++i) {
        TcpPacket* p = TcpPacket::newpkt(flow, empty, i + 1, 64);
        p->set_dst(8); p->set_pathid(0);
        exits.insert(leaf->getNextHop(*p, NULL)->at(0)); p->free();
    }
    expect(exits.size() == 8,
           "lost healthy GCN must not leave an expired congested path excluded forever");
    expect(FatTreeSwitch::_paper_sglb_diag_remote_expired > 0,
           "local-only fallback must diagnose unknown expired remote state");
    std::vector<SglbGcnRecord> old_records;
    old_records.push_back(SglbGcnRecord(1, 1, true, 1.0, 1.0, 1.0, 3));
    SglbGcnPacket* old = SglbGcnPacket::newpkt(flow, empty, 7, old_records,
        congestion.version + 100, congestion.generated_at);
    leaf->receive_paper_sglb_gcn(*old); old->free();
    FatTreeSwitch::PaperSglbRemoteState after_old;
    expect(leaf->paper_sglb_remote_state(7, 1, after_old) &&
           after_old.version == congestion.version,
           "a source-expired GCN must not resurrect stale congestion even with a larger version");
    filter.drop = false;
    advance(events,finished+interval);
    for (int i = 0; i < 80; ++i)
        data_output->receivePacket(*TcpPacket::newpkt(flow, data_route, i + 1, 1000));
    advance(events, finished+interval+4.0);
    FatTreeSwitch::PaperSglbRemoteState fresh;
    expect(leaf->paper_sglb_remote_state(7, 1, fresh) && fresh.version > congestion.version &&
           fresh.remote_queue > 0.4 && fresh.generated_at > congestion.generated_at,
           "fresh congestion must replace the expired snapshot after activity returns");
    std::cout << "paper SGLB lost-feedback expiry and fresh-recovery tests passed\n";
}
