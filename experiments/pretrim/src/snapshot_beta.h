#pragma once
#include <cstdint>
#include <algorithm>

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
struct PauseSample {
 uint64_t pg, xoff, sampled_free;
};
}
