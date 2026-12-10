#include "uet_nscc.h"
#include "dcqcn_mlx.h"
#include "snapshot_beta.h"
#include <cassert>
int main(){
    constexpr uint64_t rtt=8000000, mtu=4150;
    pretrim::UetNscc cc(mtu,4086,rtt,400,true);
    auto initial=cc.window_bytes();
    assert(cc.nack(1,0,mtu,true,true,rtt,24000,rtt));
    assert(cc.window_bytes()==initial-mtu);
    assert(!cc.nack(1,0,mtu,true,true,rtt+1,24000,rtt));
    cc.ack(2*mtu,false,rtt,rtt+2,24000);
    assert(cc.nack(2,0,mtu,true,true,3*rtt,24000,rtt));
    assert(cc.window_bytes()==2*mtu && cc.nack_qa()==1);
    assert(cc.nack(2,1,mtu,true,true,3*rtt+1,24000,rtt));
    assert(cc.window_bytes()==2*mtu && cc.nack_qa()==1);
    auto c=pretrim::DcqcnMlxConfig::nvidia_barre();
    pretrim::DcqcnMlxState rate(400,c);
    assert(rate.nack_at(1) && rate.rate()==200);
    assert(!rate.on_cnp_at(2) && rate.rate()==200);
    assert(!rate.decrease_at(3));
    assert(rate.decrease_at(1+uint64_t(c.decrease_us*1000000)));
    for(unsigned d=2;d<=128;d*=2){
        auto v=pretrim::relative_pause_alpha(16384,16384/d,0,0,192*1024);
        assert(v.divisor==d && v.within_budget);
    }
    auto v=pretrim::relative_pause_alpha(16384,0,0,0,192*1024);
    assert(v.divisor==128 && !v.within_budget);
}
