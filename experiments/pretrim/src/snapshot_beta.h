#pragma once
#include <cstdint>
#include <algorithm>

namespace pretrim {
// The 64-NIC study uses XOFF = 8192 + floor(shared_free / 16).
struct BetaSnapshot {
 uint64_t pg, xoff, num, den;

 static BetaSnapshot from_alpha16(uint64_t pg,uint64_t xoff,uint64_t margin,bool discrete) {
  const uint64_t pg_margin=xoff>pg ? xoff-pg : 0;
  const uint64_t usable=pg_margin>margin ? pg_margin-margin : 0;
  const uint64_t free_upper=16*(xoff-8192)+15;
  const uint64_t numerator=16*usable, denominator=17*free_upper;
  if(discrete)return {pg,xoff,std::min<uint64_t>(15,256*numerator/denominator),256};
  return {pg,xoff,numerator,denominator};
 }
 uint64_t limit(uint64_t shared_free) const {
  return num*shared_free/den;
 }
};
}
