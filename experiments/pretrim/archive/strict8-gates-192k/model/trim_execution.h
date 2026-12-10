#pragma once
#include <cstdint>
#include "ingress_margin_threshold.h"

namespace pretrim {
enum class TrimThresholdPolicy { Fixed, Rho, Ingress, TxMargin };
inline const char* trim_policy_name(TrimThresholdPolicy p) {
 return p==TrimThresholdPolicy::Fixed?"fixed":p==TrimThresholdPolicy::Rho?"ingress-rho":p==TrimThresholdPolicy::TxMargin?"tx-margin":"ingress-gate";
}

// All PGs in the current switch MMU belong to data priority 3 and share XOFF.
// Ingress gating compares current occupancy (not predicted post-admission).
inline uint64_t trim_limit(TrimThresholdPolicy policy,uint64_t fixed,
 uint32_t rho_ppm,uint64_t margin_bytes,uint64_t xoff,uint64_t max_pg) {
 if(policy==TrimThresholdPolicy::Fixed)return fixed;
 if(policy==TrimThresholdPolicy::Ingress)return xoff>margin_bytes?xoff-margin_bytes:0;
 if(policy==TrimThresholdPolicy::TxMargin){
  const uint64_t remaining=xoff>max_pg?xoff-max_pg:0;
  return remaining>margin_bytes?remaining-margin_bytes:0;
 }
 return ingress_margin_threshold(static_cast<int64_t>(xoff)-static_cast<int64_t>(max_pg),rho_ppm);
}
inline bool trim_compare(TrimThresholdPolicy policy,bool enabled,uint64_t queue,
 uint64_t packet,uint64_t max_pg,uint64_t limit) {
 if(!enabled)return false;
 if(policy==TrimThresholdPolicy::Ingress)return max_pg>=limit;
 return queue>limit||packet>limit-queue;
}

struct IngressTrimLatch {
 bool active=false;
 bool update(bool paused,uint64_t max_pg,uint64_t c,uint64_t hysteresis=32768,unsigned scheme=0) {
  const uint64_t d=c>hysteresis?c-hysteresis:0;
  if(scheme==1){
   // Only PAUSE can arm; once armed, actual/observed XON cannot release.
   // D is live, and equality is deliberately not a release condition.
   if(active){if(max_pg<d)active=false;}
   else if(paused&&max_pg>=c&&!(c==0&&max_pg==0))active=true;
   return active;
  }
  if(!paused||(c==0&&max_pg==0))active=false;
  else if(active){if(max_pg<=d)active=false;}
  else if(max_pg>=c)active=true;
  return active;
 }
};

struct TrimExecutionState {
 bool paused=false;
 uint64_t limit=UINT64_MAX,episode=0,sample_time=0;
 // No physical event epoch is consulted: true->true is one observed episode,
 // even if a complete unpause/re-pause occurred between samples.
 template<class Compute> bool sample(bool actual_paused,uint64_t now,Compute compute) {
  if(actual_paused==paused)return false;
  paused=actual_paused;sample_time=now;
  if(paused){limit=compute();++episode;}else limit=UINT64_MAX;
  return true;
 }
};
}
