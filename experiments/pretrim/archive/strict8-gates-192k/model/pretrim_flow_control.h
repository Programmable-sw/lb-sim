#ifndef PRETRIM_FLOW_CONTROL_H
#define PRETRIM_FLOW_CONTROL_H
#include <algorithm>
#include <cstdint>
#include <map>
#include <set>
#include <utility>
#include "network_timing.h"
namespace pretrim {
// Time units are supplied by the simulation (picoseconds in production).
class PretrimDomain {
public:
 enum State {NORMAL,BACKPRESSURED,PROBING,RECOVERING};
 State state=NORMAL;uint64_t base_rtt=NETWORK_RTT_PS,epoch=0,start=0,next=0;
 uint64_t probe_psn=0,probe_attempt=0,probe_deadline=0,quota=2,used=0;
 uint64_t probes=0,successes=0,failures=0,probe_timeouts=0,activations=0;
 uint64_t gated_time=0,backpressure_time=0,recovery_start=0,window_ack=0;
 unsigned backoff=0;
 bool extra_enabled=false,extra_registered=false,extra_active=false,extra_budget_available=true;
 uint64_t extra_start=0,extra_at=0,extra_end=0,extra_sent=0,extra_success=0,extra_failed=0,extra_ack=0;
 std::set<uint64_t> missing;
 std::set<std::pair<uint64_t,uint64_t>> feedback;
 struct Sent {uint64_t attempt,epoch;bool acknowledged;};
 std::map<uint64_t,Sent> sent_after;
 bool normal()const{return state==NORMAL;}
 bool recovering()const{return state==RECOVERING;}
 void release_gate(uint64_t now){if(!normal())gated_time+=now-start;state=NORMAL;probe_psn=probe_deadline=0;extra_active=false;}
 void observe_rtt(uint64_t rtt){if(rtt)base_rtt=std::min(base_rtt,rtt);}
 uint64_t interval()const{return base_rtt*(uint64_t(1)<<std::min(4u,backoff));}
 bool nack(uint64_t now,uint64_t psn,uint64_t attempt,bool current){
  if(!current||!feedback.insert({psn,attempt}).second)return false;
  missing.insert(psn);
  bool failed=state==PROBING&&probe_psn==psn&&probe_attempt==attempt;
  if(state==NORMAL){++activations;++epoch;start=now;backoff=0;sent_after.clear();next=now+interval();state=BACKPRESSURED;}
  else if(state==RECOVERING){++epoch;sent_after.clear();backoff=0;next=now+interval();state=BACKPRESSURED;}
  else if(failed){++failures;if(extra_active){++extra_failed;extra_active=false;}else{backoff=std::min(4u,backoff+1);next=now+interval();}probe_psn=0;probe_deadline=0;state=BACKPRESSURED;}
  if(extra_enabled&&!extra_registered&&state==BACKPRESSURED&&backoff==4){extra_registered=true;extra_start=now;extra_end=next;extra_at=now+(next-now)/2;}
  return true;
 }
 bool allow(uint64_t now,uint64_t psn,bool retransmission)const{
  if(normal())return true;
  if(state==RECOVERING)return now<next&&used<quota;
  return state==BACKPRESSURED&&(now>=next||extra_due(now))&&retransmission&&missing.count(psn);
 }
 bool extra_due(uint64_t now)const{return extra_enabled&&extra_registered&&!extra_sent&&extra_budget_available&&now==extra_at&&now<next;}
 void sent(uint64_t now,uint64_t psn,uint64_t attempt,bool retransmission){
  if(normal())return;
  sent_after[psn]=Sent{attempt,epoch,false};
  if(state==BACKPRESSURED){extra_active=extra_due(now);if(extra_active)++extra_sent;state=PROBING;probe_psn=psn;probe_attempt=attempt;probe_deadline=now+1000000000ULL;++probes;}
  else if(state==RECOVERING)++used;
 }
 bool ack(uint64_t now,uint64_t psn,uint64_t attempt,bool fast_resume=false){
  missing.erase(psn);auto it=sent_after.find(psn);
  if(normal()||it==sent_after.end()||it->second.epoch!=epoch||it->second.attempt!=attempt||it->second.acknowledged)return false;
  if(fast_resume&&(state!=PROBING||probe_psn!=psn||probe_attempt!=attempt))return false;
  it->second.acknowledged=true;
  if(extra_active&&state==PROBING&&probe_psn==psn&&probe_attempt==attempt){++extra_success;extra_ack=now;extra_active=false;}
  if(fast_resume){++successes;backpressure_time+=now-start;close(now);return true;}
  if(state!=RECOVERING){backpressure_time+=now-(recovery_start?recovery_start:start);state=RECOVERING;recovery_start=now;quota=2;used=0;next=now+base_rtt;probe_psn=probe_deadline=0;++successes;}
  ++window_ack;return true;
 }
 void confirmed(uint64_t psn){
  missing.erase(psn);sent_after.erase(psn);
  auto it=feedback.lower_bound({psn,0});
  while(it!=feedback.end()&&it->first==psn)it=feedback.erase(it);
 }
 void close(uint64_t now){if(!normal())gated_time+=now-start;state=NORMAL;missing.clear();sent_after.clear();probe_psn=probe_deadline=0;extra_active=false;}
 void tick(uint64_t now,uint64_t native_bdp_packets){
  if(state==PROBING&&now>=probe_deadline){state=BACKPRESSURED;extra_active=false;probe_psn=probe_deadline=0;next=now;++probe_timeouts;}
  if(state==RECOVERING&&now>=next){
   if(window_ack){quota=std::min<uint64_t>(quota*2,std::max<uint64_t>(2,native_bdp_packets));if(quota>=native_bdp_packets){close(now);return;}}
   used=window_ack=0;next=now+base_rtt;
  }
 }
 uint64_t wake_at(uint64_t now)const{
  if(state==PROBING)return std::max(now+1,probe_deadline);
  if(state==RECOVERING)return std::max(now+1,next);
  if(extra_enabled&&extra_registered&&!extra_sent&&extra_at>now)return std::min(next,extra_at);
  return next>now?next:now+base_rtt;
 }
};
}
#endif
