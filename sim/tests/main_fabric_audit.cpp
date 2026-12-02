#include "fabric_audit.h"
#include <cassert>
#include <iostream>
int main() {
    if(std::getenv("HTSIM_A2A_QA_AGGREGATE"))MrcGlbExperiment::instance().mode=MrcGlbExperiment::HG;
    FabricAudit audit;int key;
    audit.xoff(&key,"LS1->US2(0)",3,90*1000000ULL,1000,900);
    audit.state(&key,"LS1->US2(0)",3,91*1000000ULL,true,true,true);
    audit.state(&key,"LS1->US2(0)",3,110*1000000ULL,true,false,false);
    audit.xon(&key,"LS1->US2(0)",3,111*1000000ULL);
    audit.state(&key,"LS1->US2(0)",3,112*1000000ULL,false,false,true);
    auto& p=audit.ports[&key].pg[3];
    assert(p.episodes==1&&p.resumes==1&&p.request_ps==21000000);
    assert(p.paused_ps==21000000&&p.blocked_ps==19000000&&p.idle_blocked_ps==19000000);
    assert(p.bins[0].blocked_ps==9000000&&p.bins[1].blocked_ps==10000000);
    assert(p.samples[0][1]==111000000);
    audit.queueChange(&key,"LS1->US2(0)",1,0,1000,false);
    audit.queueChange(&key,"LS1->US2(0)",1,200, -1000,true);
    auto& q=audit.queue_stats[std::make_pair(&key,1u)];
    assert(q.bytes==0&&q.peak==1000&&q.area==200000&&q.ecn==1);
    if(A2aQaAudit::enabled()) {
        int nic;
        audit.state(&nic,"SRC0->LS0",3,0,false,true,true);
        audit.state(&nic,"SRC0->LS0",3,100,false,true,false);
        audit.state(&nic,"SRC0->LS0",3,300,false,true,true);
        audit.state(&nic,"SRC0->LS0",3,400,false,false,true);
        assert(audit.ports[&nic].pg[3].pending_idle_ps==200);
    }
    std::cout<<"PASS passive PFC episodes, actual blocked integrals, fixed-bin splitting\n";
}
