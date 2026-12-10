#include "network_timing.h"
#include "artifact_cc.h"
#include "artifact_lb.h"
#include <cassert>
int main(){
 using namespace pretrim;
 static_assert(NETWORK_PROPAGATION_NS==1000,"link delay");
 static_assert(NETWORK_PIPELINE_NS==0,"switch delay");
 static_assert(NETWORK_RTT_PS==8337120,"propagation plus data and ACK serialization");
 static_assert(NETWORK_BDP_BYTES==416856,"400 Gbit/s times unloaded RTT");
 assert(network_bdp_packets(4150)==100);
 assert(network_bdp_wire_packets(4150)==101);
 assert(network_bdp_wire_packets(4150,83001)==2); // fractional byte still needs another wire packet
 ArtifactNscc ns(4086,NETWORK_RTT_PS,NETWORK_RATE_GBPS,50);
 assert(ns.base_rtt_ps()==8337120);
 assert(ns.bdp_bytes()==416856&&ns.max_window_bytes()==625284);
 assert(ns.window_bytes()==50*4086); // explicit algorithm window, not a BDP
 ArtifactReps r(8,network_bdp_packets(4150),10);
 assert(r.timeout(0));r.feedback(1,true,11);
 for(int i=0;i<100;++i)assert(r.take_explore());
 assert(!r.take_explore());
}
