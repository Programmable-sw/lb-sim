#include "dcqcn_mlx.h"
#include <cassert>
#include <cmath>
using namespace pretrim;
bool near(double a,double b){return std::abs(a-b)<1e-9;}
int main(){
 // Alpha initialization and immediate first-CNP decrease are independent.
 auto exact=DcqcnMlxConfig::nvidia_barre();exact.first_cnp_initialize=false;
 exact.alpha_initial_override=1;
 DcqcnMlxState exact_state(400,exact);
 assert(near(exact_state.alpha(),1));
 assert(!exact_state.on_cnp_at(100000000));
 assert(near(exact_state.alpha(),1)&&near(exact_state.rate(),400));
 assert(exact_state.decrease_at(102000000));
 assert(near(exact_state.rate(),380));

 auto normal=DcqcnMlxConfig::nvidia_barre();normal.first_cnp_initialize=false;
 DcqcnMlxState normal_state(400,normal);
 assert(normal_state.awaiting_first_cnp() && near(normal_state.alpha(),0));
 assert(!normal_state.on_cnp_at(100000000));
 assert(!normal_state.awaiting_first_cnp() && near(normal_state.rate(),400));
 assert(normal_state.decrease_at(102000000));
 assert(near(normal_state.alpha(),(1./256)*(255./256)));
 assert(normal_state.rate()<400 && normal_state.rate()>399);
 auto c=DcqcnMlxConfig::nvidia_barre();
 assert(c.byte_reset==2097088 && near(c.ai_gbps,.010)&&near(c.hai_gbps,.050));
 DcqcnMlxState s(400,c),other(400,c);
 s.advance_alpha(100000000);assert(near(s.alpha(),1023./1024)&&s.rate()==400);
 assert(s.on_cnp_at(100000000));assert(near(s.rate(),380)&&s.target()==400);
 s.advance_alpha(101000000);double a=(1020./1024)*(1023./1024)+4./1024;assert(near(s.alpha(),a));
 s.on_cnp_at(101000000);assert(near(s.rate(),380));
 assert(s.decrease_at(102000000));assert(near(s.rate(),361)&&s.target()==400);
 assert(!s.decrease_at(102000000));
 // Boundary feedback belongs to the new half-open interval, not the one just closed.
 double before=s.alpha();s.on_cnp_at(102000000);assert(near(s.alpha(),before));
 s.advance_alpha(103000000);assert(near(s.alpha(),before*1020./1024+4./1024));
 s.advance_alpha(113000000);assert(near(s.alpha(),(before*1020./1024+4./1024)*std::pow(1020./1024,10)));
 DcqcnMlxState limited(400,c);limited.on_cnp_at(0);limited.recover(false);
 double limited_rate=limited.rate();limited.on_cnp_at(500000);
 assert(!limited.decrease_at(1000000));assert(limited.timer_stage()==1&&limited.rate()==limited_rate);
 assert(other.rate()==400&&near(other.alpha(),1023./1024));
 DcqcnMlxState r(400,c);r.on_cnp_at(0);
 assert(r.recover(false)==1);assert(r.timer_stage()==1&&r.byte_stage()==0);assert(r.rate()>380);
 assert(!r.note_sent_bytes(c.byte_reset-1));assert(r.note_sent_bytes(1));
 assert(r.recover(true)==1);assert(r.byte_stage()==1);
 assert(r.recover(false)==1);assert(r.recover(true)==2);
 double target=r.rate();r.on_cnp_at(2000000);assert(r.decrease_at(2000000));assert(near(r.target(),target));
 assert(r.timer_stage()==0&&r.byte_stage()==0);
 c.fast_cycles=2;DcqcnMlxState f(400,c);f.on_cnp_at(0);assert(f.recover(false)==0);
 // Bound never crosses the configured minimum, even under sustained congestion.
 for(unsigned i=1;i<10000;++i){f.on_cnp_at(i*2000000ULL);f.decrease_at(i*2000000ULL);}assert(f.rate()>=.001);
 double low=f.rate();f.recover(false);assert(f.rate()>low); // timer works without any TX byte credit
 // Saturated decrease must not invalidate an already running recovery stage.
 DcqcnMlxState floor(.001,c);floor.on_cnp_at(0);floor.recover(false);
 floor.on_cnp_at(2000000);assert(!floor.decrease_at(2000000));assert(floor.timer_stage()==1);

}
