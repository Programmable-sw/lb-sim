#pragma once
#include <cstdint>
#include <deque>
#include <functional>
#include <map>
#include <set>
#include <stdexcept>
namespace astra_rdma {
// Zero limit preserves native scheduling. A finite limit counts ACK-incomplete messages.
class MessageWindow {
 struct Item {uint64_t id;std::function<void()> launch;};
 size_t limit_;
 std::map<int,std::deque<Item>> pending_;
 std::map<int,size_t> active_;
 std::map<uint64_t,int> running_;
 std::set<uint64_t> seen_;
 void pump(int src){
  auto& q=pending_[src];
  while(!q.empty()&&(!limit_||active_[src]<limit_)){
   Item item=std::move(q.front());q.pop_front();
   running_.emplace(item.id,src);++active_[src];item.launch();
  }
 }
public:
 explicit MessageWindow(size_t limit):limit_(limit){}
 void submit(uint64_t id,int src,std::function<void()> launch){
  if(!seen_.insert(id).second)throw std::logic_error("duplicate message submission");
  pending_[src].push_back({id,std::move(launch)});pump(src);
 }
 void complete(uint64_t id){
  auto it=running_.find(id);if(it==running_.end())throw std::logic_error("unknown/duplicate completion");
  int src=it->second;running_.erase(it);--active_[src];pump(src);
 }
 size_t active(int src)const{auto it=active_.find(src);return it==active_.end()?0:it->second;}
 bool empty()const{if(!running_.empty())return false;for(auto& q:pending_)if(!q.second.empty())return false;return true;}
};
}
