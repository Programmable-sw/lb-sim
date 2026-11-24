#include "dcqcn_mlx.h"
#include <cassert>
#include <cmath>
int main(){
 pretrim::DcqcnMlxConfig c; c.g=1.0/256; c.first_cnp_rate=1; c.clamp_target=false;
 pretrim::DcqcnMlxState s(400,c);
 assert(s.on_cnp());assert(s.alpha()==1);assert(s.rate()==400);
 assert(!s.on_cnp());assert(!s.on_cnp());assert(s.rate()==400);
 assert(s.decrease_tick());assert(s.rate()==200);assert(s.target()==400);
 assert(!s.decrease_tick());assert(s.rate()==200);
 s.alpha_tick();assert(s.alpha()==1);s.alpha_tick();assert(s.alpha()==255.0/256);
 for(int i=0;i<5;++i)assert(s.recover()==0);
 assert(s.stage()==5);assert(s.recover()==1);assert(s.recover()==2);
 s.on_cnp();assert(s.decrease_tick());assert(s.stage()==0);
 double rate=s.rate();s.on_cnp();s.decrease_tick();assert(s.target()>rate); // unclamped in stage 0
 c.clamp_target=true;pretrim::DcqcnMlxState t(400,c);t.on_cnp();t.decrease_tick();t.on_cnp();t.decrease_tick();assert(t.target()==200);
 c.first_cnp_rate=.5;pretrim::DcqcnMlxState u(400,c);u.on_cnp();assert(u.rate()==200&&u.target()==200);
}
