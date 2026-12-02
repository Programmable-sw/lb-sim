#include "../glb_audit.h"
#include <cassert>
#include <sstream>
int main() {
    GlbAudit audit(true);
    const std::array<double,5> factors = {{0, .25, .5, .75, 1}};
    audit.path(1, 2, 3, 0, factors, .5, 1);
    audit.path(1, 2, 3, 1, factors, .5, 1);
    audit.path(1, 2, 3, 100000000, factors, .8, 2);
    audit.selection(1, 2, 0, {1, 1}, {3, 4}, {0}, 3);
    audit.selection(1, 2, 1, {1, 1}, {3, 4}, {1}, 4);
    audit.selection(1, 2, 2, {2, 1}, {3, 4}, {0}, 3);
    audit.selection(1, 2, 3, {1, 1}, {3, 4}, {0}, 3, {.051,.099});
    audit.feedback(1, 2, 3, 100, 80, true);
    audit.generated(3, 2, 40, 80);
    audit.feedback(1, 2, 3, 200, 80, false, true);
    audit.queueSelection({true,true},{false,true},{true,true},{0},0);
    audit.queueSelection({true,true},{false,true},{true,true},{1},1);
    std::ostringstream out; audit.dump(out, 100000001);
    const std::string s = out.str();
    assert(s.find("level_changes=1") != std::string::npos);
    assert(s.find("membership_tie_changes=1") != std::string::npos);
    assert(s.find("GLB_AUDIT_DISTRIBUTION") != std::string::npos);
    assert(s.find("same_level_spread_max=0.048") != std::string::npos);
    assert(s.find("membership_quality_changes=1") != std::string::npos);
    assert(s.find("bin=1") != std::string::npos);
    assert(s.find("arrival_delay_ps_max=20") != std::string::npos);
    assert(s.find("sample_to_generation_ps_max=40") != std::string::npos);
    assert(s.find("generated_age_ps_max=120") != std::string::npos);
    assert(s.find("GLB_AUDIT_QUEUE_SELECTION data_decisions=2 available_paths=4 known_hot_paths=2 top4_slots=2 hot_top4_slots=1 selected_hot=1 healthy_alternative_decisions=2 hot_with_healthy=1 selected_unknown=0") != std::string::npos);
    GlbAudit disabled(false); disabled.path(1,2,3,0,factors,.5,1);
    disabled.queueSelection({true},{true},{true},{0},0);
    std::ostringstream empty; disabled.dump(empty, 0); assert(empty.str().empty());
    GlbAudit unknown(true);
    unknown.queueSelection({true,true,false},{false,true,false},{false,true,false},{0,1},0);
    std::ostringstream unknown_out;unknown.dump(unknown_out,0);
    assert(unknown_out.str().find("known_hot_paths=1 top4_slots=2 hot_top4_slots=1 selected_hot=0 healthy_alternative_decisions=0 hot_with_healthy=0 selected_unknown=1")!=std::string::npos);
}
