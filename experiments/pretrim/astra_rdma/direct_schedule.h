#pragma once
#include <algorithm>
#include <functional>
#include <stdexcept>
#include <vector>
namespace astra_rdma {
// Direct cyclic peer order. Receive-driven native progression or ACK-driven strict window.
class DirectSchedule {
 int ranks_,window_;bool strict_,started_=false;
 std::vector<int> next_;
 std::function<void(int,int)> launch_;
 void advance(int src){if(next_.at(src)<ranks_){int offset=next_[src]++;launch_(src,(src+offset)%ranks_);}}
public:
 DirectSchedule(int ranks,int window,bool strict,std::function<void(int,int)> launch):
  ranks_(ranks),window_(window),strict_(strict),next_(ranks,1),launch_(std::move(launch)){
  if(ranks<2||window<1)throw std::invalid_argument("invalid direct schedule");
 }
 void start(){if(started_)throw std::logic_error("already started");started_=true;
  for(int s=0;s<ranks_;++s)for(int i=0;i<std::min(window_,ranks_-1);++i)advance(s);
 }
 void received(int dst){if(!strict_)advance(dst);}
 void sent(int src){if(strict_)advance(src);}
};
}
