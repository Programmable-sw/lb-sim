#include <cstdlib>
#include <iostream>
#include "eventlist.h"
#include "datacenter/fat_tree_topology.h"
#include "datacenter/fat_tree_switch.h"
#include "tcppacket.h"

class DropSink : public PacketSink {
    std::string name = "glb_slow_drop";
public:
    void receivePacket(Packet& packet) { packet.free(); }
    const std::string& nodename() { return name; }
};
int main(int argc, char** argv) {
    EventList events;
    FatTreeTopology::set_tiers(2);
    FatTreeSwitch::_strategy = FatTreeSwitch::PAPER_SGLB;
    const queue_type model = argc > 1 ? LOSSLESS : COMPOSITE_ECN_LB;
    FatTreeTopology topology(8, speedFromMbps((uint64_t)100), 100000,
        NULL, &events, NULL, model, timeFromUs(1.0), timeFromUs(1.0));
    FatTreeSwitch::initialize_paper_sglb(&topology, timeFromUs(1.0));
    PacketFlow flow(NULL); DropSink sink; Route route; route.push_back(&sink);
    topology.queues_nup_nlp[0][1][0]->receivePacket(
        *TcpPacket::newpkt(flow, route, 1, 1000));
    while (events.now() < timeFromUs(2000.0) && events.doNextEvent()) {}
    if (!FatTreeSwitch::_paper_sglb_diag_gcn_updates) {
        std::cerr << "FAIL: supported queue must notify GLB of congestion without lookup\n";
        return 1;
    }
    if (events.doNextEvent()) {
        std::cerr << "FAIL: slow-link GCN self-load must not perpetuate GLB feedback/timers\n";
        return 1;
    }
    std::cout << "paper SGLB slow-link feedback quiescence passed\n";
}
