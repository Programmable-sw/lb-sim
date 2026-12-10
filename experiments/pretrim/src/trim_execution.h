#pragma once
#include <cstdint>
#include "ingress_margin_threshold.h"

namespace pretrim {
enum class TrimThresholdPolicy { Fixed, Rho, Ingress, TxMargin, IngressXon, ContinuousBeta, DiscreteBeta, PauseAlpha, FixedAlpha128, Tail };
inline bool uses_pause_alpha(TrimThresholdPolicy p) {
 return p==TrimThresholdPolicy::PauseAlpha || p==TrimThresholdPolicy::FixedAlpha128;
}
inline bool uses_snapshot_beta(TrimThresholdPolicy p) {
 return p==TrimThresholdPolicy::ContinuousBeta || p==TrimThresholdPolicy::DiscreteBeta;
}
inline bool uses_ingress_gate(TrimThresholdPolicy p) {
 return p==TrimThresholdPolicy::Ingress || p==TrimThresholdPolicy::IngressXon;
}
inline const char* trim_policy_name(TrimThresholdPolicy p) {
 if(p==TrimThresholdPolicy::IngressXon)return "ingress-xon";
 if(p==TrimThresholdPolicy::ContinuousBeta)return "beta-continuous";
 if(p==TrimThresholdPolicy::DiscreteBeta)return "beta-discrete";
 if(p==TrimThresholdPolicy::Tail)return "tail";
 if(p==TrimThresholdPolicy::FixedAlpha128)return "fixed-1over128";
 if(p==TrimThresholdPolicy::PauseAlpha)return "pause-alpha";
 return p==TrimThresholdPolicy::Fixed?"fixed":p==TrimThresholdPolicy::Rho?"ingress-rho":p==TrimThresholdPolicy::TxMargin?"tx-margin":"ingress";
}

// All PGs in the current switch MMU belong to data priority 3 and share XOFF.
inline uint64_t ingress_trim_limit(uint64_t xoff,uint64_t margin_bytes) {
 return xoff>margin_bytes?xoff-margin_bytes:0;
}
inline uint64_t trim_limit(TrimThresholdPolicy policy,uint64_t fixed,
 uint32_t rho_ppm,uint64_t margin_bytes,uint64_t xoff,uint64_t max_pg) {
 if(policy==TrimThresholdPolicy::Fixed)return fixed;
 if(uses_ingress_gate(policy))return ingress_trim_limit(xoff,margin_bytes);
 if(policy==TrimThresholdPolicy::TxMargin){
  const uint64_t remaining=xoff>max_pg?xoff-max_pg:0;
  return remaining>margin_bytes?remaining-margin_bytes:0;
 }
 return ingress_margin_threshold(static_cast<int64_t>(xoff)-static_cast<int64_t>(max_pg),rho_ppm);
}
inline bool trim_compare(TrimThresholdPolicy policy,bool effective_gate,uint64_t queue,
 uint64_t packet,uint64_t limit) {
 return effective_gate && (uses_ingress_gate(policy) || queue>limit || packet>limit-queue);
}

struct IngressTrimLatch {
 bool active=false;
 bool update(bool observed_paused,uint64_t max_contributing_pg,uint64_t live_limit, bool release_below_xon=false) {
  if(release_below_xon && active){
   const uint64_t xon=live_limit>32768 ? live_limit-32768 : 0;
   active=max_contributing_pg>=xon;
   return active;
  }
  active=observed_paused && (active || (max_contributing_pg>0 && max_contributing_pg>=live_limit));
  return active;
 }
};

struct TrimExecutionState {
 bool paused=false;
 IngressTrimLatch ingress_gate;
 unsigned pause_alpha_divisor=0;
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
