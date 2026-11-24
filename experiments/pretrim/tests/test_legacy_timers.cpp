#include "protocols.h"
#include <cassert>
#include <cmath>
int main(){
 pretrim::DcqcnState s(400,1.0/256,.08,.8,1,10485760,true);
 assert(s.on_timer_cnp());assert(s.current_rate()==200);assert(s.alpha()==1);
 assert(!s.independent_decrease_tick()); // first feedback must not cut twice
 s.independent_alpha_tick();assert(s.alpha()==255.0/256);
 double a=s.alpha();assert(!s.on_timer_cnp());assert(!s.on_timer_cnp());
 assert(s.current_rate()==200 && s.alpha()==a); // feedback only latches flags
 s.independent_alpha_tick();double next=a*255/256+1.0/256;assert(s.alpha()==next);
 assert(s.independent_decrease_tick());assert(s.target_rate()==200);assert(std::abs(s.current_rate()-200*(1-next/2))<1e-10);
 assert(!s.independent_decrease_tick()); // one cut per flagged interval
 s.independent_alpha_tick();assert(s.alpha()==next*255/256); // separate flags
 assert(s.recover()==pretrim::DcqcnRecovery::FAST);
 double target=s.target_rate();assert(s.recover()==pretrim::DcqcnRecovery::ACTIVE);assert(std::abs(s.target_rate()-target-.08)<1e-10);
 target=s.target_rate();assert(s.recover()==pretrim::DcqcnRecovery::HYPER);assert(std::abs(s.target_rate()-target-.8)<1e-10);
 assert(!s.note_acked_bytes(10485759));assert(s.note_acked_bytes(1));s.recover();assert(!s.note_acked_bytes(1));
}
