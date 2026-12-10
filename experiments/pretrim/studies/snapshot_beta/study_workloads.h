#pragma once
#include "pair_keys.h"
#include <array>
#include <cstdint>

namespace study {
// Split integer byte budgets exactly, distributing the remainder across peers.
inline uint64_t share(uint64_t budget, int count, int index) {
 return budget/count + (index < static_cast<int>(budget%count));
}
inline uint64_t moe64_bytes(int src, int dst) {
 constexpr uint64_t source_budget = (248ULL<<20)/64;
 if (src==56) return share(source_budget,63,dst-(dst>56));
 const uint64_t hot = share(62ULL<<20,63,src-(src>56));
 if (dst==56) return hot;
 return share(source_budget-hot,62,dst-(dst>src)-(dst>56));
}

struct Qp {int id,src,dst,key,start_ns; uint64_t bytes;};

inline std::array<Qp,21> incast_qps() {
 std::array<Qp,21> qps;
 for(int lane=0;lane<10;++lane){
  for(int source_index=0;source_index<2;++source_index){
   const int id=2*lane+source_index,src=8*source_index;
   qps[id]={id,src,56,pair_key(src,56,lane),0,2U<<20};
  }
 }
 qps[20]={20,32,57,30000,55000,2U<<20};
 return qps;
}
}
