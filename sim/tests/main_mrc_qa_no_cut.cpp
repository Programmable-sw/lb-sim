#include "../mrc_nscc.h"
#include <cassert>
#include <iostream>
static MrcNscc model() {
    MrcNscc m;m.configure(7000000,400000000000ULL,5000000,4096,352256,0,4160);return m;
}
int main() {
    auto normal=model(),nc=model();nc.diagnosticQaNoCut(true);
    normal.onAck(12000001,true,4096,30000000,24576);
    nc.onAck(12000001,true,4096,30000000,24576);
    assert(normal.counters().quick==1 && nc.counters().quick==1);
    assert(normal.cwndBytes()==4160 && nc.cwndBytes()==352256);
    assert(normal.epoch().ignoreBytes==nc.epoch().ignoreBytes);
    assert(normal.epoch().ignoredBytes==nc.epoch().ignoredBytes);
    assert(normal.epoch().achievedBytes==nc.epoch().achievedBytes);
    assert(normal.epoch().endTime==nc.epoch().endTime);
    assert(nc.counters().adjustments==0 && nc.counters().proportional==0);
    assert(nc.lastQa().wouldShrink && !nc.lastQa().actualShrink);
    assert(normal.lastQa().wouldShrink && normal.lastQa().actualShrink);
    assert(nc.lastQa().achieved==0 && nc.lastQa().delayHigh);
    normal=model();nc=model();nc.diagnosticQaNoCut(true);
    for(unsigned i=1;i<200;++i) {
        normal.onAck(i*1000,false,4096,7000000,0);
        nc.onAck(i*1000,false,4096,7000000,0);
        assert(normal.cwndBytes()==nc.cwndBytes());
    }
    normal=model();nc=model();nc.diagnosticQaNoCut(true);
    for(unsigned i=0;i<100;++i) {
        normal.onAck(i*1000,true,4096,17000000,0);
        nc.onAck(i*1000,true,4096,17000000,0);
    }
    normal.onAck(7000001,true,4096,17000000,0);
    nc.onAck(7000001,true,4096,17000000,0);
    assert(normal.counters().multiplicative==1 && nc.counters().multiplicative==1);
    assert(normal.cwndBytes()==nc.cwndBytes());
    auto one=model();one.diagnosticQaNoCut(true,12000002);
    one.onAck(12000001,true,4096,30000000,24576);
    assert(one.cwndBytes()==4160); // Non-target QA must retain its real cut.
    one=model();one.diagnosticQaNoCut(true,12000001);
    one.onAck(12000001,true,4096,30000000,24576);
    assert(one.cwndBytes()==352256 && one.lastQa().intervened);
    normal=model();nc=model();nc.diagnosticQaNoCut(true);
    normal.onLoss(1,4096,0);nc.onLoss(1,4096,0);
    assert(normal.cwndBytes()==nc.cwndBytes() && normal.cwndBytes()==348160);
    normal.configure(7000000,400000000000ULL,5000000,4096,4160,0,4160);
    nc=normal;nc.diagnosticQaNoCut(true);
    normal.onAck(12000001,true,4096,30000000,0);nc.onAck(12000001,true,4096,30000000,0);
    assert(normal.cwndBytes()==nc.cwndBytes() && !nc.lastQa().wouldShrink);
    nc=model();nc.diagnosticQaNoCut(true);
    nc.onAck(12000001,false,4096,30000000,0);
    assert(nc.counters().quick==1 && nc.counters().fair==0 && nc.counters().adjustments==0);
    std::cout<<"PASS QA-only cut intervention, epoch/ignore/return, non-QA growth and MD isolation\n";
}
