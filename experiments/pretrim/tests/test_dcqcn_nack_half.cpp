#include "dcqcn_mlx.h"
#include <cassert>
#include <cmath>
int main(){
 auto c=pretrim::DcqcnMlxConfig::selected_default();c.initial_gbps=400;
 pretrim::DcqcnMlxState a(400,c),b(400,c);
 assert(a.nack_at(1000000));assert(a.rate()==200&&a.target()==400);
 assert(!a.nack_at(2000000));assert(a.rate()==200);
 assert(a.nack_at(5000000));assert(a.rate()==100&&a.target()==400);
 assert(b.rate()==400);
 a.recover();double r=a.rate();assert(r>100);
 assert(a.nack_at(9000000));assert(a.rate()==r*.5&&a.target()==r);
 a.on_cnp_at(9000000);assert(!a.decrease_at(10000000));
 auto d=c;d.min_gbps=100;pretrim::DcqcnMlxState low(400,d);
 assert(low.nack_at(1));assert(low.nack_at(4000001));assert(!low.nack_at(8000001));
}
