#include "common_nack_cc.h"
#include <cassert>
int main(){
 for(bool origin:{false,true}){
  pretrim::CommonNackCc c(100,4150,4,625284,64);
  assert(c.nack(7,0,4150,origin,true));
  assert(c.window_bytes()==99*4150);
  assert(!c.nack(7,0,4150,origin,true));
  assert(!c.nack(7,1,4150,origin,false));
  assert(c.window_bytes()==99*4150);
  assert(c.nack(7,1,4150,origin,true));
  assert(c.window_bytes()==98*4150);
  assert(c.nack(8,0,1000,origin,true));
  assert(c.window_bytes()==98*4150-1000);
  assert(c.nack(9,0,999999,origin,true));
  assert(c.window_bytes()==4150);
 }
}
