#include "pretrim_flow_control.h"
#include <cassert>
int main(){
 using pretrim::PretrimDomain;
 PretrimDomain d;d.observe_rtt(10);d.nack(100,7,0,true);d.sent(110,7,1,true);
 assert(!d.ack(111,7,0,true));assert(!d.normal()); // historical attempt
 assert(!d.ack(112,8,0,true));assert(!d.normal()); // not the probe
 assert(d.ack(120,7,1,true));assert(d.normal());assert(d.gated_time==20);
 assert(!d.ack(121,7,1,true));assert(d.normal()); // duplicate feedback
 assert(d.allow(120,9,false)); // only FC gate opens, not CC credit
 assert(d.nack(122,9,0,true));assert(!d.normal()); // real new PRETRIM restarts
 assert(!d.nack(123,9,0,true)); // no repeated epoch restart
 d.sent(132,9,1,true);assert(!d.ack(133,7,1,true));assert(!d.normal());
 assert(d.ack(140,9,1,true));assert(d.normal());
 PretrimDomain old;old.observe_rtt(10);old.nack(100,7,0,true);old.sent(110,7,1,true);
 assert(old.ack(120,7,1));assert(old.recovering()); // old mode unchanged
 PretrimDomain timeout;timeout.observe_rtt(10);timeout.nack(0,3,0,true);timeout.sent(10,3,1,true);
 timeout.tick(1000000010,4);assert(!timeout.ack(1000000011,3,1,true)); // no stale probe unlock
}
