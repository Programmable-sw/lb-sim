#include "event_resume.h"
#include <cassert>
#include <set>
int main(){
 pretrim::ResumeBatchClock c;
 const uint64_t base=254282080,slot=4000000,period=16000000;
 for(int src=0;src<128;++src){
  auto a=c.plan(7,3,112,src,base),b=c.plan(7,3,113,src,base+500);
  assert(a.base==base&&b.base==base);
  assert(a.batch>=0&&a.batch<4);
  assert(b.batch==(a.batch+1)%4);
  assert(a.due>=base&&b.due>=base+500);
  assert((a.due-base)%period==uint64_t(a.batch)*slot);
  assert((b.due-base)%period==uint64_t(b.batch)*slot);
  assert(c.plan(7,3,112,src,a.due).due==a.due);
  assert(c.plan(7,3,112,src,a.due+1).due==a.due+period);
  assert(c.plan(7,3,112,src,base+9*period).batch==a.batch);
 }
 assert(c.plan(6,3,96,0,base+123).base==base+123);
 assert(c.plan(7,4,112,0,base+321).base==base+321);
 // State cancellation is checked at actual batch execution, not just planning.
 pretrim::ResumeEpisodes t;t.change(112,3,true);t.record(base,112,3,0,0);
 t.change(112,3,false);auto records=t.take(base+1,112,3,1);assert(records.size()==1);
 t.change(112,3,true);t.change(112,3,false);assert(!t.can_resume(112,3,1));
 assert(t.can_resume(112,3,2));
}
