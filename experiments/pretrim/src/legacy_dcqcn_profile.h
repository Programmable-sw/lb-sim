#ifndef PRETRIM_LEGACY_DCQCN_PROFILE_H
#define PRETRIM_LEGACY_DCQCN_PROFILE_H
#include <string>
namespace pretrim {
struct LegacyDcqcnProfile {
 double ai=5,hai=50,recovery_us=55;
 unsigned fast_cycles=5;
 bool independent_timers=false;
};
inline bool is_legacy_dcqcn_profile(const std::string& s){
 return s=="legacy"||s=="legacy-fixed"||s=="legacy-hpcc-timers"||s=="legacy-ai-only"||s=="legacy-recovery-only"||s=="legacy-fast-only"||s=="legacy-timers-only";
}
inline LegacyDcqcnProfile legacy_dcqcn_profile(const std::string& s){
 LegacyDcqcnProfile p;
 if(s=="legacy-ai-only"||s=="legacy-hpcc-timers"){p.ai=.08;p.hai=.8;}
 if(s=="legacy-recovery-only"||s=="legacy-hpcc-timers")p.recovery_us=300;
 if(s=="legacy-fast-only"||s=="legacy-hpcc-timers")p.fast_cycles=1;
 if(s=="legacy-timers-only"||s=="legacy-hpcc-timers")p.independent_timers=true;
 return p;
}
}
#endif
