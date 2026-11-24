#include "pooled_event.h"
#include <cassert>
#include <functional>
#include <iostream>
#include <memory>
#include <vector>
int main(){
 EventList e;Logged before("before");unsigned n=0;
 std::function<void()> next;
 next=[&](){if(++n<1000000)pretrim::PooledEvent::schedule(e,e.now(),next);};
 pretrim::PooledEvent::schedule(e,0,next);
 while(e.doNextEvent()){}
 Logged after("after");assert(n==1000000);assert(after.get_id()-before.get_id()<=3);
 std::vector<int> order;
 pretrim::PooledEvent::schedule(e,10,[&](){order.push_back(1);pretrim::PooledEvent::schedule(e,10,[&](){order.push_back(3);});});
 pretrim::PooledEvent::schedule(e,10,[&](){order.push_back(2);});
 auto owned=std::make_shared<int>(7);std::weak_ptr<int> weak=owned;
 pretrim::PooledEvent::schedule(e,11,[owned](){assert(*owned==7);});owned.reset();
 assert(!weak.expired());while(e.doNextEvent()){}
 assert((order==std::vector<int>{1,2,3}));assert(weak.expired());
 e.setEndtime(20);
 Logged before_rejected("before-rejected");
 for(unsigned i=0;i<10000;++i){
  auto rejected=std::make_shared<int>(9);std::weak_ptr<int> released=rejected;
  pretrim::PooledEvent::schedule(e,20+i,[rejected](){assert(false);});
  rejected.reset();assert(released.expired());
 }
 Logged after_rejected("after-rejected");
 assert(after_rejected.get_id()-before_rejected.get_id()<=2);
 assert(!e.doNextEvent());
 std::cout<<"1000000 callbacks reuse bounded logged sources; FIFO and capture release verified\n";
}
