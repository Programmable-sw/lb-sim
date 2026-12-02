#include "message_window.h"
#include <cassert>
#include <vector>
int main(){
 astra_rdma::MessageWindow w(8);std::vector<int> launched;
 for(int i=0;i<12;++i)w.submit(i,0,[&,i](){launched.push_back(i);});
 assert(launched.size()==8&&w.active(0)==8);
 w.submit(100,1,[&](){launched.push_back(100);});assert(w.active(1)==1);
 w.complete(3);assert(launched.back()==8&&w.active(0)==8);
 bool bad=false;try{w.complete(3);}catch(const std::logic_error&){bad=true;}assert(bad);
 for(int i:{0,1,2,4,5,6,7,8,9,10,11,100})w.complete(i);
 assert(w.empty());
 astra_rdma::MessageWindow native(0);
 for(int i=0;i<20;++i)native.submit(i,0,[](){});
 assert(native.active(0)==20);
}
