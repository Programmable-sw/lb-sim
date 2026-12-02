#include "config.h"
#include <cstdlib>
#include <iostream>
#include "network.h"
#include "rocepacket.h"

static void expect(bool value, const char* message) {
    if (!value) {
        std::cerr << message << std::endl;
        std::exit(1);
    }
}

int main() {
    Packet::set_packet_size(1000);
    PacketFlow flow(NULL);
    RocePacket* packet = RocePacket::newpkt(flow, 1, 1000, false, true, 2);

    // MRC/REPS select logical endpoint identities before GLB selects the
    // physical source-leaf uplink.
    packet->set_mrc_ev(37);
    packet->set_routing_entropy(9001);
    packet->set_reps_entropy(true);
    packet->set_pathid(3);
    packet->set_pathid(1); // simulated packet-GLB physical override

    expect(packet->mrc_ev() == 37, "GLB must preserve the endpoint MRC EV");
    expect(packet->routing_entropy() == 9001 && packet->reps_entropy(),
           "GLB must preserve the endpoint REPS entropy");
    expect(packet->path_id() == 1,
           "feedback path must identify the actual GLB egress");
    packet->free();
    std::cout << "Combined LB metadata semantics passed\n";
    return 0;
}
