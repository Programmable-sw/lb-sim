#include "adaptive_threshold.h"
#include <cassert>
int main(){
 using pretrim::adaptive_threshold;
 assert(adaptive_threshold(8000,1000,1)==1000);
 assert(adaptive_threshold(0,0,1)==0);
 assert(adaptive_threshold(8000,1000,.5)<adaptive_threshold(8000,1000,1));
 assert(adaptive_threshold(4000,1000,1)<adaptive_threshold(8000,1000,1));
 assert(adaptive_threshold(8000,1000,2)>adaptive_threshold(8000,1000,1));
}
