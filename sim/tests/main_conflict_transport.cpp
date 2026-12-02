#include "../conflict_transport_audit.h"
#include "../mrc_nscc.h"
#include <cassert>
#include <sstream>
int main() {
    assert(!ConflictTransportAudit::selected(nullptr, 1));
    assert(ConflictTransportAudit::selected("1,2,42",42));
    assert(!ConflictTransportAudit::selected("1,2,42",4));
    ConflictTransportAudit a;
    a.transition(0, 1); a.transition(100, 3); a.transition(200, 0);
    a.finish(300);
    assert(a.duration(1)==100 && a.duration(3)==100 && a.duration(0)==100);
    a.finish(400); assert(a.duration(0)==200);
    ConflictTransportAudit clipped;
    clipped.transition(900000000,4); clipped.transition(1100000000,12); clipped.finish(1200000000);
    assert(clipped.duration(4)==200000000 && clipped.early(4)==100000000);
    assert(clipped.duration(12)==100000000 && clipped.early(12)==0);
    MrcNscc m; m.configure(7000000,400000000000ULL,5000000,4096,352256,0,4160);
    auto c=m.configuration();
    assert(c.networkRtt==7000000 && c.wireMtu==4160 && c.qaGate==3);
    assert(c.alpha>0 && c.initialCwnd==352256 && c.gamma==.8);
    assert(m.counters().adjustments==0 && m.cwndBytes()==352256);
    m.configure(8000000,400000000000ULL,5000000,4096,352256,0,4160);
    assert(m.configuration().networkRtt==8000000);
    m.configure(7000000,400000000000ULL,5000000,4096,1,0,4160);
    assert(m.configuration().initialCwnd==m.cwndBytes());
    assert(m.configuration().initialCwnd==4160);
    m.configure(7000000,400000000000ULL,5000000,4096,10000000,0,4160);
    assert(m.configuration().initialCwnd==m.cwndBytes());
    assert(m.configuration().initialCwnd==m.maxCwndBytes());
}
