#include "../../src/trim_execution.h"
#include <cassert>
int main(){
 using namespace pretrim;
 auto p=TrimThresholdPolicy::TxMargin;
 assert(trim_limit(p,102400,125000,262144,1100000,140000)==697856);
 assert(trim_limit(p,102400,125000,262144,400000,137856)==0);
 assert(trim_limit(p,102400,125000,262144,400000,400001)==0);
 TrimExecutionState s;unsigned calls=0;
 auto compute=[&](){++calls;return trim_limit(p,0,0,262144,1100000,140000);};
 assert(s.sample(true,1,compute)&&calls==1&&s.limit==697856);
 assert(!s.sample(true,2,compute)&&calls==1);
 assert(!trim_compare(p,s.paused,690000,4000,s.limit));
 assert(trim_compare(p,s.paused,697000,4000,s.limit));
 assert(s.sample(false,3,compute)&&calls==1);
 assert(!trim_compare(p,s.paused,900000,4000,s.limit));
 assert(s.sample(true,4,compute)&&calls==2);
}
