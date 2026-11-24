#include "legacy_dcqcn_profile.h"
#include <cassert>
int main(){
 auto b=pretrim::legacy_dcqcn_profile("legacy-fixed");assert(b.ai==5&&b.hai==50&&b.recovery_us==55&&b.fast_cycles==5&&!b.independent_timers);
 auto a=pretrim::legacy_dcqcn_profile("legacy-ai-only");assert(a.ai==.08&&a.hai==.8&&a.recovery_us==55&&a.fast_cycles==5&&!a.independent_timers);
 auto r=pretrim::legacy_dcqcn_profile("legacy-recovery-only");assert(r.ai==5&&r.hai==50&&r.recovery_us==300&&r.fast_cycles==5&&!r.independent_timers);
 auto f=pretrim::legacy_dcqcn_profile("legacy-fast-only");assert(f.ai==5&&f.hai==50&&f.recovery_us==55&&f.fast_cycles==1&&!f.independent_timers);
 auto t=pretrim::legacy_dcqcn_profile("legacy-timers-only");assert(t.ai==5&&t.hai==50&&t.recovery_us==55&&t.fast_cycles==5&&t.independent_timers);
 auto h=pretrim::legacy_dcqcn_profile("legacy-hpcc-timers");assert(h.ai==.08&&h.hai==.8&&h.recovery_us==300&&h.fast_cycles==1&&h.independent_timers);
 assert(!pretrim::is_legacy_dcqcn_profile("mlx"));assert(!pretrim::is_legacy_dcqcn_profile("typo"));
 for(auto s:{"legacy","legacy-fixed","legacy-ai-only","legacy-fast-only","legacy-recovery-only","legacy-timers-only","legacy-hpcc-timers"})assert(pretrim::is_legacy_dcqcn_profile(s));
}
