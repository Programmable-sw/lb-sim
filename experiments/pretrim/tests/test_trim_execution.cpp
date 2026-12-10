#include "trim_execution.h"
#include "snapshot_beta.h"
#include <cassert>
using namespace pretrim;
int main() {
 IngressTrimLatch latch;
 assert(!latch.update(false,110,100));
 assert(!latch.update(true,0,0));          // An empty contributing set cannot open a zero limit.
 assert(!latch.update(true,99,100));
 assert(latch.update(true,100,100));       // The live limit includes equality.
 assert(latch.update(true,0,100));         // All contributing PGs have drained.
 assert(latch.update(true,0,200));         // XOFF can rise in the same PAUSE.
 assert(!latch.update(false,200,100));     // Resume releases even a deep PG.
 assert(!latch.update(true,99,100));       // A new episode must arm independently.
 assert(latch.update(true,99,90));         // A falling live limit can arm the gate.
 assert(!latch.update(false,0,0));
 assert(latch.update(true,1,0));
 assert(latch.update(true,0,0));
 IngressTrimLatch with_xon;
 assert(with_xon.update(true,100000,100000,true));
 assert(with_xon.update(false,67232,100000,true));  // equality holds across resume
 assert(!with_xon.update(false,67231,100000,true));
 assert(!with_xon.update(false,100001,100000,true));
 const uint64_t free=18481152, xoff=8192+free/16;
 auto continuous=BetaSnapshot::from_alpha16(0,xoff,196608,false);
 auto discrete=BetaSnapshot::from_alpha16(0,xoff,196608,true);
 assert(discrete.num==12 && discrete.den==256);
 assert(continuous.limit(free)>=discrete.limit(free));
 assert(continuous.limit(free)-discrete.limit(free)<free/256);
 assert(discrete.limit(free/2)==discrete.limit(free)/2);
 assert(BetaSnapshot::from_alpha16(xoff,xoff,196608,false).limit(free)==0);
 assert(BetaSnapshot::from_alpha16(0,8192,196608,true).limit(0)==0);
 const uint64_t pool=16*1024*1024, reserve=192*1024;
 for(unsigned divisor : {32u,64u,128u}){
  const uint64_t needed=reserve+17*pool/(16*divisor);
  const uint64_t limit=8192+pool/16;
  auto at=select_pause_alpha(pool,limit,limit-needed,reserve);
  auto below=select_pause_alpha(pool,limit,limit-needed+1,reserve);
  assert(at.divisor==divisor && at.within_budget);
  assert(below.divisor==std::min(2*divisor,128u) && below.within_budget==(divisor<128));
 }
 assert(!select_pause_alpha(0,8192,0,reserve).within_budget);
 assert(!select_pause_alpha(pool,8192,99999,reserve).within_budget);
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
 assert(!trim_compare(TrimThresholdPolicy::Fixed,false,101,1,100));
 assert(!trim_compare(TrimThresholdPolicy::Fixed,true,99,1,100));
 assert(trim_compare(TrimThresholdPolicy::Fixed,true,100,1,100));
 assert(trim_compare(TrimThresholdPolicy::Rho,true,0,4150,0));
 assert(trim_compare(TrimThresholdPolicy::Fixed,true,UINT64_MAX,1,100));
 assert(!trim_compare(TrimThresholdPolicy::Ingress,false,9999,4150,100));
 assert(trim_compare(TrimThresholdPolicy::Ingress,true,0,1,100));
 assert(trim_limit(TrimThresholdPolicy::Fixed,102400,250000,262144,1000000,900000)==102400);
 assert(trim_limit(TrimThresholdPolicy::Rho,0,250000,0,900000,800000)==22222);
 assert(trim_limit(TrimThresholdPolicy::Ingress,0,250000,262144,1000000,999999)==737856);
 assert(trim_limit(TrimThresholdPolicy::Ingress,0,250000,262144,1000,0)==0);
 assert(trim_limit(TrimThresholdPolicy::Rho,0,250000,0,100,101)==0);
}
