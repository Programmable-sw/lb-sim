#include "../a2a_qa_audit.h"
#include <cassert>
#include <iostream>
int main() {
    A2aQaFlow f;f.start(100);
    f.transition(100,2); // PSN blocked before QA
    MrcNscc::QaObservation q;q.time=200;q.before=525000;q.after=49152;q.actualShrink=true;
    f.model(200,q,true,0,49152);
    f.transition(200,1); // gap cleared, now independent CC wait
    f.transition(250,9);f.other_data=true; // another QP occupies this NIC
    f.model(300,q,false,0,525000); // window recovered
    f.transition(300,0);f.finish(400);
    assert(f.masks[2]==100 && f.masks[1]==50 && f.masks[9]==50);
    assert(f.post[1]==50 && f.post[9]==50);
    assert(f.post_other_data_ps==50);
    assert(f.qa_count==1 && f.cut_bytes==475848 && f.md_count==0);
    assert(f.first_cwnd_idle==200 && f.last_cwnd_idle==250);
    assert(f.psn_release==200 && f.pfc_release==200);
    f.finish(400);assert(f.post[1]==50);
    std::cout<<"PASS passive A2A QA union waits, NIC masking and release accounting\n";
}
