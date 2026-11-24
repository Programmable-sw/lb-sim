#include "event_resume.h"
#include "pretrim_flow_control.h"
#include <cassert>
int main(){
 pretrim::ResumeEpisodes s(2,100);
 assert(s.change(112,3,true)==1);assert(s.change(112,3,true)==1);
 assert(s.record(0,112,3,0,2));assert(s.record(1,112,3,0,3));assert(s.size()==1);
 assert(s.record(1,112,3,1,3));assert(!s.record(1,112,3,2,3));assert(s.overflow==1);
 s.change(112,3,false);assert(s.can_resume(112,3,1));
 auto records=s.take(2,112,3,1);assert(records.size()==2&&s.size()==0);
 assert(s.change(112,3,true)==2);assert(!s.can_resume(112,3,1));
 s.record(3,112,3,0,2);s.cleanup(104);assert(s.size()==0&&s.expired==1);
 pretrim::ResumeFence f;
 assert(f.nack(1));assert(f.resume(1,1));assert(!f.resume(1,1));
 assert(!f.nack(1));assert(f.nack(2));assert(!f.resume(1,2));
 assert(f.resume(2,2));assert(!f.nack(1));
 pretrim::ResumeFence early;assert(!early.resume(3,3));assert(!early.nack(3));assert(early.nack(4));
 assert(!early.resume(3,4));assert(early.gate_episode==4);
 // A stable notification must be cancelled even if re-paused and unpaused
 // again before the old deadline: epoch, not merely !paused, is required.
 s.change(112,3,false);auto e=s.episodes[{112,3}].epoch;
 s.change(112,3,true);s.change(112,3,false);assert(!s.can_resume(112,3,e));
 pretrim::PretrimDomain d;d.observe_rtt(10);d.nack(0,7,0,true);d.sent(10,7,1,true);
 d.release_gate(12);assert(d.normal()&&d.missing.count(7));assert(d.allow(12,7,true));
 // Missing Resume leaves the old bounded probe and ACK recovery available.
 pretrim::PretrimDomain lost;lost.observe_rtt(10);lost.nack(0,8,0,true);
 assert(lost.allow(10,8,true));lost.sent(10,8,1,true);assert(lost.ack(20,8,1));assert(lost.recovering());
}
