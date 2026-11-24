#include "pretrim_flow_control.h"
#include <cassert>
using pretrim::PretrimDomain;
PretrimDomain maximum(){
 PretrimDomain d;d.extra_enabled=true;d.observe_rtt(10);d.nack(0,1,0,true);
 for(int a=1;a<=4;++a){auto at=d.next;d.sent(at,1,a,true);d.nack(at+1,1,a,true);}
 return d;
}
int main(){
 auto d=maximum();auto end=d.next;assert(d.extra_at==d.extra_start+80);
 assert(d.wake_at(d.extra_start)==d.extra_at);
 assert(!d.allow(d.extra_at-1,1,true));assert(d.allow(d.extra_at,1,true));
 assert(!d.allow(d.extra_at,2,true));assert(!d.allow(d.extra_at,1,false));
 assert(!d.allow(d.extra_at+1,1,true)); // no late rescheduling
 d.sent(d.extra_at,1,5,true);assert(d.extra_sent==1);assert(!d.allow(d.extra_at,1,true));
 d.nack(d.extra_at+3,1,5,true);assert(d.next==end&&d.backoff==4);
 assert(!d.nack(d.extra_at+4,1,5,true));assert(!d.allow(d.extra_at+4,1,true));
 d.sent(end,1,6,true);d.nack(end+1,1,6,true);assert(d.extra_sent==1);
 auto s=maximum();s.sent(s.extra_at,1,5,true);assert(!s.ack(s.extra_at+1,1,4));
 assert(s.ack(s.extra_at+2,1,5));assert(s.recovering()&&s.extra_success==1);
 s.close(s.extra_at+3);s.nack(s.extra_at+4,2,0,true);assert(s.extra_sent==1);
 auto b=maximum();b.extra_budget_available=false;assert(!b.allow(b.extra_at,1,true));assert(b.allow(b.next,1,true));
 auto missed=maximum();auto mid=missed.extra_at;assert(!missed.allow(mid+1,1,true));
 missed.sent(missed.next,1,5,true);missed.nack(missed.next+1,1,5,true);assert(missed.extra_at==mid);
 auto timeout=maximum();timeout.sent(timeout.extra_at,1,5,true);timeout.tick(timeout.probe_deadline,4);assert(!timeout.extra_active&&timeout.state==PretrimDomain::BACKPRESSURED);
}
