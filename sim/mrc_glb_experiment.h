#ifndef HTSIM_MRC_GLB_EXPERIMENT_H
#define HTSIM_MRC_GLB_EXPERIMENT_H
#include <cstdlib>
#include <set>
#include <sstream>
#include <string>
#include <cstdint>
// Explicit experiment dispatch only. Legacy presets never enter these branches.
struct MrcGlbExperiment {
    enum Mode { OFF,H,HG,SHADOW };
    Mode mode=OFF;
    bool qa_no_cut=false;
    uint32_t qa_flow=0;
    uint64_t qa_time=0;
    static MrcGlbExperiment& instance() { static MrcGlbExperiment e;return e; }
    bool set(const std::string& value) {
        if(value=="H")mode=H;else if(value=="HG")mode=HG;
        else if(value=="H-shadow")mode=SHADOW;else return false;
        return true;
    }
    bool enabled() const {return mode!=OFF;}
    bool monitor() const {return mode==HG || mode==SHADOW;}
    const char* name() const {return mode==H?"H":mode==HG?"HG":mode==SHADOW?"H-shadow":"off";}
    static bool trace(uint32_t id) {
        static const std::set<uint32_t> flows=[] {
            std::set<uint32_t> r;const char* p=std::getenv("HTSIM_CONFLICT_ROUTE_FLOWS");
            if(!p)p=std::getenv("HTSIM_CONFLICT_TRACE_FLOWS");
            if(!p)return r;
            std::stringstream s(p);std::string v;
            while(std::getline(s,v,','))if(!v.empty())r.insert(std::strtoul(v.c_str(),NULL,10));
            return r;
        }();return flows.count(id)!=0;
    }
    static bool dataEligible(bool roce,bool ev,bool source_up,bool background) {
        return roce && ev && source_up && !background;
    }
};
#endif
