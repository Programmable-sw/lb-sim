#include "../../src/common_nack_cc.h"
#include <cassert>
int main(){
 pretrim::CommonNackCc c(50,4096);
 auto w=c.window_bytes();
 assert(c.nack(1,0,4096,true,true,true));assert(c.window_bytes()==w);
 assert(!c.nack(1,0,4096,true,true,true));
 assert(c.nack(1,1,4096,true,true,true));assert(c.window_bytes()==w);
 assert(c.nack(2,0,4096,false,true,true));assert(c.window_bytes()==w-4096);
 c.ack(4096,true);assert(c.window_bytes()<w-4096);
 assert(c.pretrim_decreases()==0);
}
