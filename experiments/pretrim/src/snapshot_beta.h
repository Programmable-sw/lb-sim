#pragma once
#include <cstdint>
#include <algorithm>
#include "trim_execution.h"

namespace pretrim {
struct PauseAlpha {
 unsigned divisor;
 bool within_budget;
};
// Seven hardware coefficients. Saturation at the minimum can exceed the budget.
inline PauseAlpha relative_pause_alpha(uint64_t capacity,uint64_t queue,uint64_t xoff,uint64_t pg,uint64_t guard) {
 const uint64_t margin=xoff>pg?xoff-pg:0;
 const uint64_t usable=margin>guard?margin-guard:0;
 const uint64_t extra=usable-usable/17-(usable%17!=0);
 const __uint128_t cap=static_cast<__uint128_t>(queue)+extra;
 for(unsigned d=2;d<=128;d*=2)
  if(capacity && cap*d>=capacity)return {d,true};
 return {128,false};
}
inline uint64_t floor_cell(uint64_t bytes){return bytes - bytes%256;}
inline uint64_t register_bytes(uint64_t bytes,TrimThresholdPolicy policy){
 if(policy==TrimThresholdPolicy::Smart2)return floor_cell(bytes);
 return ((bytes+255)/256)*256;
}
inline PauseAlpha register_pause_alpha(uint64_t free,uint64_t xoff,uint64_t pg){
 const uint64_t margin=xoff>pg?xoff-pg:0;
 for(unsigned d=2;d<=128;d*=2)
  if(free && static_cast<__uint128_t>(margin)*d>=free)return {d,true};
 return {128,false};
}
inline bool ingress_risk_gate(bool paused,bool active,uint64_t pg,uint64_t xoff){
 const uint64_t on=floor_cell(xoff*3/4);
 const uint64_t off=on>32768?on-32768:0;
 return paused && (active ? pg>off : pg>on);
}
struct PauseSample {
 uint64_t pg, xoff, sampled_free;
};
}
