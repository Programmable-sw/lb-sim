#include "trim_execution.h"
#include "snapshot_beta.h"
#include <cassert>
using namespace pretrim;
int main() {
 const uint64_t pool=16*1024*1024, guard=192*1024;
 for(unsigned d=2;d<=128;d*=2){
  auto exact=relative_pause_alpha(pool,pool/d,guard,0,guard);
  assert(exact.divisor==d && exact.within_budget);
 }
 assert(!relative_pause_alpha(pool,0,guard,guard,guard).within_budget);
 TrimExecutionState s;
 unsigned computes=0;
 auto install=[&](){++computes;return uint64_t(100);};
 assert(!s.sample(false,0,install));
 assert(s.sample(true,3,install));
 assert(s.paused && s.limit==100 && s.episode==1 && s.sample_time==3);
 assert(!s.sample(true,6,[&](){++computes;return uint64_t(20);}));
 assert(computes==1 && s.limit==100); // refresh and undetected XON/re-XOFF
 assert(s.paused); // actual XON between polls cannot clear sampled state
 assert(s.sample(false,9,install));
 assert(!s.paused && s.limit==UINT64_MAX);
 assert(!s.sample(false,12,install)); // a short intervening pause is not latched
 assert(s.sample(true,15,install) && s.episode==2 && computes==2);
 assert(!trim_compare(false,101,1,100));
 assert(!trim_compare(true,99,1,100));
 assert(trim_compare(true,100,1,100));
 assert(trim_compare(true,0,4150,0));
 assert(trim_compare(true,UINT64_MAX,1,100));
}
