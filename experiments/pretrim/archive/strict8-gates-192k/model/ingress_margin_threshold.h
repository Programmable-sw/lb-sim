#pragma once
#include <cstdint>
#include <stdexcept>
#include <vector>
namespace pretrim {
struct IngressMarginPg {int ingress; uint64_t occupancy; bool xoff;};
struct IngressMarginSnapshot {
 int ingress=-1; int64_t margin=0; uint64_t occupancy=0; bool any_xoff=false;
};
inline IngressMarginSnapshot minimum_ingress_margin(uint64_t xoff,const std::vector<IngressMarginPg>& pgs){
 IngressMarginSnapshot s;s.margin=static_cast<int64_t>(xoff);
 for(const auto&p:pgs){
  s.any_xoff=s.any_xoff||p.xoff;
  int64_t m=static_cast<int64_t>(xoff)-static_cast<int64_t>(p.occupancy);
  if(m<s.margin){s.margin=m;s.ingress=p.ingress;s.occupancy=p.occupancy;}
 }
 return s;
}
inline uint64_t ingress_margin_threshold(int64_t margin,uint32_t rho_ppm){
 if(rho_ppm==0||rho_ppm>=1000000)throw std::invalid_argument("rho must be in (0,1)");
 if(margin<=0)return 0;
 // alpha=1/16, exact byte floor; bounded by the model's 20MiB switch MMU.
 if(static_cast<uint64_t>(margin)>UINT64_MAX/(16ULL*rho_ppm))throw std::overflow_error("margin product overflow");
 return static_cast<uint64_t>(margin)*16ULL*rho_ppm/17000000ULL;
}
inline bool ingress_margin_trim(bool paused,uint64_t queue_bytes,uint32_t packet_bytes,uint64_t threshold){
 return paused&&(queue_bytes>threshold||packet_bytes>threshold-queue_bytes);
}
}
