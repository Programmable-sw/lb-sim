#include <cstdlib>
#include <iostream>
#include <set>
#include "eventlist.h"
#include "datacenter/fat_tree_topology.h"
#include "datacenter/fat_tree_switch.h"
#include "rocepacket.h"

static void expect(bool ok, const char* message) {
    if (!ok) { std::cerr << "FAIL: " << message << '\n'; std::exit(1); }
}

int main() {
    srandom(17);
    EventList events;
    FatTreeTopology::set_tiers(2);
    FatTreeSwitch::_strategy = FatTreeSwitch::PAPER_SGLB;
    FatTreeSwitch::_ar_sticky = FatTreeSwitch::PER_PACKET;
    FatTreeSwitch::_paper_sglb_ablation = FatTreeSwitch::PAPER_SGLB_ABLATION_NONE;
    FatTreeTopology topology(32, speedFromMbps((uint64_t)100000), 100000,
        NULL, &events, NULL, COMPOSITE_ECN_LB, timeFromUs(1.0), timeFromUs(1.0));
    FatTreeSwitch::initialize_paper_sglb(&topology, timeFromUs(1.0));
    FatTreeSwitch* leaf = dynamic_cast<FatTreeSwitch*>(topology.switches_lp[0]);
    const uint32_t destination = topology.radix_down(TOR_TIER);
    PacketFlow normal(NULL), incast(NULL);
    normal.set_flowid(101); incast.set_flowid(102);
    incast.set_background_traffic(true);
    Route empty;
    std::set<PacketSink*> normal_exits, incast_exits, ack_exits;
    for (int i = 0; i < 256; ++i) {
        RocePacket* data = RocePacket::newpkt(normal, empty, 1, 64, false, false, destination);
        data->set_pathid(0);
        normal_exits.insert(leaf->getNextHop(*data, NULL)->at(0)); data->free();
        RocePacket* bg = RocePacket::newpkt(incast, empty, 1, 64, false, false, destination);
        bg->set_pathid(0);
        incast_exits.insert(leaf->getNextHop(*bg, NULL)->at(0)); bg->free();
        RoceAck* ack = RoceAck::newpkt(incast, empty, 64, destination);
        ack->set_pathid(0);
        ack_exits.insert(leaf->getNextHop(*ack, NULL)->at(0)); ack->free();
    }
    expect(normal_exits.size() > 1, "normal GLB flow must choose multiple actual source-leaf exits");
    expect(incast_exits.size() == 1, "ECMP override data must keep one actual source-leaf exit");
    expect(ack_exits.size() == 1, "ECMP override control must keep one actual source-leaf exit");
    expect(*incast_exits.begin() == *ack_exits.begin(), "equal override entropy must select the same data/control exit");
    std::cout << "paper SGLB override actual-egress tests passed\n";
}
