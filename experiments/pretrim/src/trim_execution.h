#pragma once
#include <cstdint>
namespace pretrim {
enum class TrimThresholdPolicy { Fixed, PauseAlpha, FixedAlpha128, Smart1, Smart2, Smart3, Tail };
inline bool cell_threshold(TrimThresholdPolicy p){
 return p==TrimThresholdPolicy::Smart1 || p==TrimThresholdPolicy::Smart2 || p==TrimThresholdPolicy::Smart3;
}
inline bool uses_pause_alpha(TrimThresholdPolicy p) {
 return cell_threshold(p) || p==TrimThresholdPolicy::PauseAlpha || p==TrimThresholdPolicy::FixedAlpha128;
}
inline const char* trim_policy_name(TrimThresholdPolicy p) {
 switch(p){
 case TrimThresholdPolicy::Smart1:return "smart1";
 case TrimThresholdPolicy::Smart2:return "smart2";
 case TrimThresholdPolicy::Smart3:return "smart3";
 case TrimThresholdPolicy::Tail:return "tail";
 case TrimThresholdPolicy::FixedAlpha128:return "fixed-1over128";
 case TrimThresholdPolicy::PauseAlpha:return "pause-alpha";
 default:return "fixed";
 }
}
inline bool trim_compare(bool paused,uint64_t queue,uint64_t packet,uint64_t limit) {
 return paused && (queue>limit || packet>limit-queue);
}

struct TrimExecutionState {
 bool paused=false;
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
