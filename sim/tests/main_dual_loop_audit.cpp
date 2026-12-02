#include "../dual_loop_audit.h"
#include <cassert>
#include <sstream>
int main() {
    auto& a=DualLoopAudit::instance();
    a.service("US0->LS_4(0)",3,990000,1010000,4160,false);
    a.queue("US0->LS_4(0)",3,0,4160,false);
    a.queue("US0->LS_4(0)",3,1000000,-4160,true);
    std::ostringstream out;a.dump(out,2000000);
    if(!DualLoopAudit::enabled())assert(out.str().empty());
    else {
        assert(a.services.at({"US0->LS_4(0)",0,false}).busy_ps==10000);
        assert(a.services.at({"US0->LS_4(0)",1,false}).busy_ps==10000);
        assert(a.queues.at("US0->LS_4(0)").area==4160000000ULL);
        assert(!out.str().empty());
    }
}
