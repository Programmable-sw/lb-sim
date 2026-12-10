#ifndef V7G_COMMON_NACK_CC_H
#define V7G_COMMON_NACK_CC_H
#include <algorithm>
#include <cstdint>
#include <set>
#include <utility>
namespace pretrim {
struct CommonFeedbackFlags {bool pretrim_origin=false,last_hop_trim=false;};
// REPS artifact b7515887, uec.cpp updateCwndOnAck_DCTCP / OnNack_DCTCP.
// Logical MTU is payload bytes in this model, not Ethernet wire length.
class CommonNackCc {
 uint64_t bytes_,mtu_,ordinary_=0,pretrim_=0,pretrim_decreases_=0,divisor_,maxwnd_,accounting_header_;
 std::set<std::pair<uint64_t,uint64_t>> feedback_;
public:
 // Optional REPS MPRDMA arithmetic; defaults retain the historical DCTCP branch.
 CommonNackCc(uint64_t initial_packets,uint64_t mtu,uint64_t divisor=3,uint64_t maxwnd=0,uint64_t accounting_header=0,uint64_t initial_bytes=0):bytes_(initial_bytes?initial_bytes:initial_packets*mtu),mtu_(mtu),divisor_(divisor),maxwnd_(maxwnd),accounting_header_(accounting_header) {}
 uint64_t accounted_bytes(uint64_t payload,uint64_t packets)const{return payload+accounting_header_*packets;}
 void ack(uint64_t payload_bytes,bool ce) {
  if(ce) bytes_=payload_bytes/divisor_>=bytes_?mtu_:std::max(mtu_,bytes_-payload_bytes/divisor_);
  else {bytes_+=payload_bytes*mtu_/bytes_;if(maxwnd_)bytes_=std::min(bytes_,maxwnd_);}
 }
 bool nack(uint64_t psn,uint64_t attempt,uint64_t payload_bytes,bool pretrim,bool current,bool exempt_event_trim=false) {
  if(!current||!feedback_.insert({psn,attempt}).second)return false;
  // Origin is observational only: every valid NACK uses the native decrease.
  if(pretrim)++pretrim_;else ++ordinary_;
  if(pretrim&&exempt_event_trim)return true;
  uint64_t old=bytes_;
  bytes_=payload_bytes>=bytes_?mtu_:std::max(mtu_,bytes_-payload_bytes);
  if(pretrim&&bytes_<old)++pretrim_decreases_;
  return true;
 }
 void acked(uint64_t psn) {
  auto it=feedback_.lower_bound({psn,0});
  while(it!=feedback_.end()&&it->first==psn)it=feedback_.erase(it);
 }
 void loss_timeout(){bytes_=bytes_<=mtu_?mtu_:std::max(mtu_,bytes_-mtu_);}
 uint64_t mtu() const{return mtu_;}
 uint64_t window_bytes() const{return bytes_;}
 double cwnd() const{return double(bytes_)/mtu_;}
 uint64_t ordinary_decreases()const{return ordinary_;}
 uint64_t pretrim_feedback()const{return pretrim_;}
 uint64_t pretrim_decreases()const{return pretrim_decreases_;}
};
}
#endif
