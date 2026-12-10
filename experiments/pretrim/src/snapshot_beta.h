#pragma once
#include <cstdint>
#include <algorithm>

namespace pretrim {
struct PauseAlpha {
 unsigned divisor;
 bool within_budget;
};
inline PauseAlpha select_pause_alpha(uint64_t free_bytes,uint64_t xoff,uint64_t pg,uint64_t reserve) {
 const uint64_t margin=xoff>pg?xoff-pg:0;
 const uint64_t usable=margin>reserve?margin-reserve:0;
 for(unsigned d : {32u,64u,128u}){
  if(free_bytes && 17*free_bytes<=16*d*usable)return {d,true};
 }
 return {128,false};
}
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
// The 64-NIC study uses XOFF = 8192 + floor(shared_free / 16).
struct BetaSnapshot {
 uint64_t pg, xoff, num, den, sampled_free;

 static BetaSnapshot from_alpha16(uint64_t pg,uint64_t xoff,uint64_t margin,bool discrete) {
  const uint64_t pg_margin=xoff>pg ? xoff-pg : 0;
  const uint64_t usable=pg_margin>margin ? pg_margin-margin : 0;
  const uint64_t free_upper=16*(xoff-8192)+15;
  const uint64_t numerator=16*usable, denominator=17*free_upper;
  if(discrete)return {pg,xoff,std::min<uint64_t>(15,256*numerator/denominator),256,0};
  return {pg,xoff,numerator,denominator,0};
 }
 uint64_t limit(uint64_t shared_free) const {
  return num*shared_free/den;
 }
};
}
