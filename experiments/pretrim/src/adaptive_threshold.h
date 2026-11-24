#pragma once
#include <cstdint>
#include <cmath>
namespace pretrim {
// Byte-accounted model; no invented hardware cell size or extra safety guard.
inline uint64_t adaptive_threshold(uint64_t free_shared,uint64_t egress_bytes,double gamma){
 return static_cast<uint64_t>(std::floor((static_cast<long double>(gamma)/(8.0L+gamma))*(static_cast<long double>(free_shared)+egress_bytes)));
}
}
