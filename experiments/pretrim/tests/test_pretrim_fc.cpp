#include "pretrim_flow_control.h"
#include <cassert>
int main(){
 using pretrim::PretrimDomain;
 PretrimDomain d;d.observe_rtt(10);assert(d.normal());
 assert(d.nack(100,7,0,true));assert(!d.normal());
 assert(!d.nack(101,7,0,true)); // duplicate does not restart or back off
 assert(!d.nack(101,8,0,false));
 assert(!d.allow(109,7,true));assert(d.allow(110,7,true));
 assert(!d.allow(110,8,false));
 d.sent(110,7,1,true);assert(!d.allow(110,9,true));
 assert(!d.ack(111,7,0)); // old attempt cannot resume
 assert(d.nack(112,7,1,true));assert(d.interval()==20);
 assert(!d.allow(131,7,true));assert(d.allow(132,7,true));
 d.sent(132,7,2,true);assert(d.ack(140,7,2));assert(d.recovering());
 assert(d.wake_at(141)==150); // traffic cannot slide the fixed RTT boundary
 assert(!d.ack(141,7,2)); // repeat ACK creates no extra credit
 assert(d.allow(140,9,false));d.sent(140,9,0,false);
 assert(d.ack(145,9,0));d.tick(150,4);assert(d.normal());
 PretrimDomain other;assert(other.normal()); // independent domain
 PretrimDomain lost;lost.observe_rtt(10);lost.nack(0,1,0,true);
 lost.sent(10,1,1,true);lost.tick(1000000010,4);assert(lost.allow(1000000010,1,true));
 uint64_t now=1000000010;
 for(int i=0;i<10;i++){
  assert(lost.allow(now,1,true));lost.sent(now,1,i+2,true);
  lost.nack(now+1,1,i+2,true);now=lost.next;
 }
 assert(lost.interval()==160); // bounded backoff
}
