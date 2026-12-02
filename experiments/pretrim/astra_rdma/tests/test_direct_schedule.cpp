#include "direct_schedule.h"
#include <cassert>
#include <vector>
int main(){
 std::vector<std::pair<int,int>> pairs;
 astra_rdma::DirectSchedule s(16,8,false,[&](int a,int b){pairs.emplace_back(a,b);});
 s.start();assert(pairs.size()==128&&pairs[0]==std::make_pair(0,1));
 s.received(0);assert(pairs.back()==std::make_pair(0,9));
 auto n=pairs.size();s.sent(0);assert(pairs.size()==n);
 astra_rdma::DirectSchedule strict(16,8,true,[&](int a,int b){pairs.emplace_back(a,b);});
 strict.start();n=pairs.size();strict.received(0);assert(pairs.size()==n);
 strict.sent(0);assert(pairs.back()==std::make_pair(0,9));
}
