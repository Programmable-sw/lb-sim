#include <cstdlib>
#include <iostream>
#include <set>
#include "eventlist.h"
#include "datacenter/fat_tree_topology.h"
#include "datacenter/fat_tree_switch.h"
#include "tcppacket.h"
#include "sglbpacket.h"

static void expect(bool ok, const char* message) {
    if (!ok) { std::cerr << "FAIL: " << message << '\n'; std::exit(1); }
}
class DropSink : public PacketSink {
    std::string name = "glb_feedback_drop";
public:
    void receivePacket(Packet& p) { p.free(); }
    const std::string& nodename() { return name; }
};
class Deadline : public EventSource {
public:
    Deadline(EventList& e) : EventSource(e, "glb_feedback_deadline") {}
    void doNextEvent() {}
};
static void advance(EventList& events, double us) {
    Deadline deadline(events);
    const simtime_picosec until = timeFromUs(us);
    events.sourceIsPending(deadline, until);
    while (events.now() < until && events.doNextEvent()) {}
}
int main(int argc, char** argv) {
    srandom(19);
    EventList events;
    FatTreeTopology::set_tiers(2);
    FatTreeTopology::set_two_tier_leaf_spine_radix(8);
    FatTreeSwitch::_strategy = FatTreeSwitch::PAPER_SGLB;
    FatTreeSwitch::_ar_sticky = FatTreeSwitch::PER_PACKET;
    FatTreeSwitch::_paper_sglb_ablation = FatTreeSwitch::PAPER_SGLB_ABLATION_NONE;
    queue_type queue_model = argc > 1 && std::string(argv[1]) == "ecn" ?
        ECN : COMPOSITE_ECN_LB;
    FatTreeTopology topology(16, speedFromMbps((uint64_t)100000), 100000,
        NULL, &events, NULL, queue_model, timeFromUs(1.0), timeFromUs(1.0));
    FatTreeSwitch::initialize_paper_sglb(&topology, timeFromUs(1.0));
    advance(events, 5.0);
    expect(FatTreeSwitch::_paper_sglb_diag_gcn_packets == 0, "idle initialization must not flood GCNs");
    DropSink sink; Route sink_route; sink_route.push_back(&sink);
    PacketFlow flow(NULL); flow.set_flowid(201);
    for (uint32_t spine = 4; spine < 8; ++spine) {
        BaseQueue* q = topology.queues_nup_nlp[spine][1][0];
        for (int i = 0; i < 80; ++i)
            q->receivePacket(*TcpPacket::newpkt(flow, sink_route, i + 1, 1000));
    }
    advance(events, 8.5);
    expect(FatTreeSwitch::_paper_sglb_diag_gcn_updates >= 4,
           "remote congestion must emit without any spine data lookup");
    FatTreeSwitch* leaf = dynamic_cast<FatTreeSwitch*>(topology.switches_lp[0]);
    FatTreeSwitch::PaperSglbRemoteState congested;
    expect(leaf->paper_sglb_remote_state(7, 1, congested) && congested.remote_queue > 0.4,
           "remote cache must contain sampled congestion");
    expect(congested.received_at >= congested.generated_at && congested.version > 0,
           "feedback must carry monotonic version and source/receive timestamps");
    const uint64_t updates_before_holdoff = FatTreeSwitch::_paper_sglb_diag_gcn_updates;
    uint64_t candidates_before = FatTreeSwitch::_paper_sglb_diag_candidate_sum;
    std::set<PacketSink*> exits;
    Route empty;
    for (int i = 0; i < 256; ++i) {
        TcpPacket* p = TcpPacket::newpkt(flow, empty, i + 1, 64);
        p->set_dst(8); p->set_pathid(0);
        PacketSink* actual = leaf->getNextHop(*p, NULL)->at(0);
        exits.insert(actual); p->free();
        bool healthy = false;
        for (uint32_t spine = 0; spine < 4; ++spine)
            healthy |= actual == topology.queues_nlp_nup[0][spine][0];
        expect(healthy, "actual Top-4 exits must exclude four worse remote paths");
    }
    expect(exits.size() == 4, "per-packet choice must exercise all four healthy actual exits");
    expect(FatTreeSwitch::_paper_sglb_diag_candidate_sum - candidates_before == 256 * 4,
           "each packet must get exactly four candidates while remote qualities differ");
    advance(events, 19.9);
    expect(FatTreeSwitch::_paper_sglb_diag_gcn_updates == updates_before_holdoff,
           "all changed profiles must respect the 15us minimum feedback interval");
    advance(events, 60.0);
    FatTreeSwitch::PaperSglbRemoteState recovered;
    expect(leaf->paper_sglb_remote_state(7, 1, recovered) && recovered.remote_queue == 0.0 &&
           recovered.remote_utilization == 0.0 && recovered.version > congested.version &&
           recovered.received_at > congested.received_at,
           "idle queue drain and utilization decay must replace stale congestion");
    std::vector<SglbGcnRecord> stale_records;
    stale_records.push_back(SglbGcnRecord(1, 1, true, 1.0, 1.0, 1.0, 3));
    SglbGcnPacket* stale = SglbGcnPacket::newpkt(flow, empty, 7, stale_records,
        congested.version, congested.generated_at);
    leaf->receive_paper_sglb_gcn(*stale); stale->free();
    FatTreeSwitch::PaperSglbRemoteState after_stale;
    expect(leaf->paper_sglb_remote_state(7, 1, after_stale) &&
           after_stale.version == recovered.version && after_stale.remote_queue == 0.0,
           "delayed stale GCN must not overwrite a newer healthy snapshot");
    FatTreeSwitch::PaperSglbRemoteState timestamp_test = recovered;
    expect(!FatTreeSwitch::paper_sglb_accept_gcn(timestamp_test, true, 1.0, 1.0, 1.0,
               3, recovered.version + 1, events.now(), congested.generated_at),
           "even a higher version cannot replace newer source-time state with an older sample");
    exits.clear();
    candidates_before = FatTreeSwitch::_paper_sglb_diag_candidate_sum;
    for (int i = 0; i < 256; ++i) {
        TcpPacket* p = TcpPacket::newpkt(flow, empty, i + 1, 64);
        p->set_dst(8); p->set_pathid(0);
        exits.insert(leaf->getNextHop(*p, NULL)->at(0)); p->free();
    }
    expect(exits.size() == 8, "drained idle paths must return to healthy Top-4 tie candidates");
    expect(FatTreeSwitch::_paper_sglb_diag_candidate_sum - candidates_before == 256 * 4,
           "each packet must still get exactly four candidates when eight paths tie");
    const uint64_t messages = FatTreeSwitch::_paper_sglb_diag_gcn_packets;
    advance(events, 120.0);
    expect(FatTreeSwitch::_paper_sglb_diag_gcn_packets == messages, "idle maintenance must stop sending messages");
    expect(!events.doNextEvent(), "GLB maintenance must quiesce without an infinite timer");
    // New direct-link activity after quiescence must rearm the producer.
    BaseQueue* q = topology.queues_nup_nlp[7][1][0];
    for (int i = 0; i < 80; ++i)
        q->receivePacket(*TcpPacket::newpkt(flow, sink_route, i + 1, 1000));
    advance(events, 124.0);
    expect(FatTreeSwitch::_paper_sglb_diag_gcn_packets > messages, "late direct-link traffic must rearm independent feedback");
    std::cout << "paper SGLB independent feedback and actual Top-4 tests passed\n";
}
