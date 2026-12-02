#include <cassert>
#include <array>
#include <list>
#include <map>
#include <set>
#include <sstream>
#include <vector>
#define private public
#include "roce.h"
#undef private
#include "eth_pause_packet.h"
#include "rocepacket.h"

int main(int argc,char** argv) {
    EventList events;
    RoceSrc src(NULL,NULL,events,speedFromMbps((uint64_t)400000));
    const bool completed=argc>1;
    src._flow_started=completed;
    src._done=completed;
    const auto state=src.flowStateForDiag();
    std::set<const void*> pause_addresses;
    for(int i=0;i<10000;i++) {
        EthPausePacket* pause=EthPausePacket::newpkt(i%2?0:10,0);
        pause_addresses.insert(pause);
        assert(pause->ref_count()==1);
        src.receivePacket(*pause);
        assert(pause->ref_count()==0);
    }
    assert(pause_addresses.size()==1); // pool must recycle ignored PFC copies
    const auto after=src.flowStateForDiag();
    assert(state.paused==after.paused && state.cwnd_pkts==after.cwnd_pkts);
    assert(state.started==after.started && state.done==after.done);
    if(completed) {
        Route route;
        RoceAck* ack=RoceAck::newpkt(src._flow,route,1000,0);
        src.receivePacket(*ack);assert(ack->ref_count()==0);
        RoceNack* nack=RoceNack::newpkt(src._flow,route,1000);
        src.receivePacket(*nack);assert(nack->ref_count()==0);
        assert(src._acks_received==0 && src._nacks_received==0);
    }
}
