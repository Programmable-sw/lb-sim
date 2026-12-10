#ifndef PRETRIM_RECEIVER_METADATA_H
#define PRETRIM_RECEIVER_METADATA_H
#include "protocols.h"
#include <cassert>
#include <map>
#include <memory>
namespace pretrim {
// QPs on one physical NIC share metadata; independent NICs do not contend.
// Aggregate accounting is updated at acquire/release, without scanning NICs.
class RxMetadataBudgets {
 public:
  explicit RxMetadataBudgets(uint32_t entries,bool per_nic=true)
   : used_(0),capacity_(entries),per_nic_(per_nic),global_(entries,&used_) {}
  void set_per_nic(bool enabled){assert(used_==0&&nics_.empty());per_nic_=enabled;}
  SharedRxBudget& for_nic(int nic){
   if(!per_nic_)return global_;
   auto& budget=nics_[nic];
   if(!budget)budget.reset(new SharedRxBudget(capacity_,&used_));
   return *budget;
  }
  uint64_t used()const{return used_;}
  uint32_t capacity()const{return capacity_;}
  uint64_t total_capacity(uint32_t nic_count)const{return uint64_t(capacity_)*(per_nic_?nic_count:1);}
  bool per_nic()const{return per_nic_;}
  uint64_t nic_used(int nic)const{
   if(!per_nic_)return global_.used();
   auto it=nics_.find(nic);return it==nics_.end()?0:it->second->used();
  }
 private:
  uint64_t used_;
  uint32_t capacity_;
  bool per_nic_;
  SharedRxBudget global_;
  std::map<int,std::unique_ptr<SharedRxBudget>> nics_;
};
}
#endif
