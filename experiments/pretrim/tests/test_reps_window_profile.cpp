#include "common_nack_cc.h"
#include <cassert>
#include <algorithm>
#include <cstdint>
int main(){
 const uint64_t mtu=4150,cap=625284;
 pretrim::CommonNackCc bdp(151,mtu,4,cap,64,416856);
 assert(bdp.window_bytes()==416856);
 assert(bdp.accounted_bytes(100*4086,100)<=bdp.window_bytes());
 assert(bdp.accounted_bytes(101*4086,101)>bdp.window_bytes());
 bdp.ack(4150,false);assert(bdp.window_bytes()==416856+4150*4150/416856);
 bdp.ack(4150,true);assert(bdp.window_bytes()==416856+4150*4150/416856-4150/4);
 pretrim::CommonNackCc cc(151,mtu,4,cap,64);
 assert(cc.accounted_bytes(151*4086,151)==626650);
 assert(cc.accounted_bytes(150*4086+4086,151)<=cc.window_bytes());
 assert(cc.accounted_bytes(151*4086+4086,152)>cc.window_bytes());
 assert(cc.accounted_bytes(17+4086,2)==17+4086+128);
 uint64_t oracle=151*mtu;
 assert(cc.window_bytes()==626650);
 for(unsigned i=0;i<50000;i++){
  uint64_t bytes=cc.accounted_bytes((i%5+1)*4086,i%5+1);bool ce=i%7<3;
  if(ce)oracle=std::max(mtu,oracle-bytes/4);
  else oracle=std::min(cap,oracle+bytes*mtu/oracle);
  cc.ack(bytes,ce);assert(cc.window_bytes()==oracle);
 }
 cc.ack(100000000,true);assert(cc.window_bytes()==mtu);
 pretrim::CommonNackCc loss(151,mtu,4,cap,64);
 assert(loss.nack(7,0,loss.accounted_bytes(4086,1),false,true));
 assert(loss.window_bytes()==150*mtu);
 assert(!loss.nack(7,0,loss.accounted_bytes(4086,1),false,true));
 assert(loss.nack(8,0,loss.accounted_bytes(4086,1),true,true));
 assert(loss.window_bytes()==149*mtu);
 pretrim::CommonNackCc legacy(50,4086);
 legacy.ack(4086,true);assert(legacy.window_bytes()==50*4086-4086/3);
}
