#include <cassert>
#include <cstdlib>
#include <iostream>
#include <vector>
#include "glb_quality.h"
#include "datacenter/fat_tree_switch.h"
static const double capacity=20971520.+58288.;
static FatTreeSwitch::PaperSglbFactors state(double local,double remote,double lu=1,double ru=1) {
    auto& m=GlbQualityModel::instance();FatTreeSwitch::PaperSglbFactors f;
    f.local_queue=m.queueFraction(local,capacity);f.remote_queue=m.queueFraction(remote,capacity);
    f.local_utilization=lu;f.remote_utilization=ru;f.remote_busyness=f.remote_queue;return f;
}
struct ChoiceStats { unsigned selected=0,candidate=0; };
static ChoiceStats choices(const std::vector<FatTreeSwitch::PaperSglbFactors>& f,unsigned bad) {
    std::vector<uint8_t> levels;for(const auto& v:f)levels.push_back(FatTreeSwitch::paper_sglb_ar_level(FatTreeSwitch::paper_sglb_value(v)));
    ChoiceStats result;std::vector<bool> available(8,true);
    for(unsigned n=0;n<4096;++n) {
        std::vector<uint64_t> ties(8);for(auto& t:ties)t=(uint64_t(random())<<32)^random();
        auto c=FatTreeSwitch::paper_sglb_strict_k_by_level(levels,available,ties,4);
        assert(c.size()==4);result.candidate+=std::find(c.begin(),c.end(),bad)!=c.end();
        result.selected+=c[random()%4]==bad;
    }
    return result;
}
int main() {
    srandom(13);FatTreeSwitch::_strategy=FatTreeSwitch::PAPER_SGLB;
    FatTreeSwitch::_paper_sglb_weight_local_queue=.35;FatTreeSwitch::_paper_sglb_weight_local_util=.1;
    FatTreeSwitch::_paper_sglb_weight_remote_queue=.35;FatTreeSwitch::_paper_sglb_weight_remote_util=.1;
    FatTreeSwitch::_paper_sglb_weight_remote_busy=.1;
    for(unsigned mode=0;mode<4;++mode) {
        auto& model=GlbQualityModel::instance();model=GlbQualityModel();
        if(mode==1 || mode==3)assert(model.setThresholds(GlbQualityModel::calibratedThresholds(102400,409600,capacity,.2,.8)));
        if(mode>=2)model.queue_reference_bytes=409600;
        std::vector<FatTreeSwitch::PaperSglbFactors> paths(8,state(0,0));
        const auto healthy=FatTreeSwitch::paper_sglb_ar_level(FatTreeSwitch::paper_sglb_value(paths[0]));
        for(unsigned i=0;i<8;++i) {
            paths[i]=state(i*8,i*8);
            assert(FatTreeSwitch::paper_sglb_ar_level(FatTreeSwitch::paper_sglb_value(paths[i]))==healthy);
        }
        paths.assign(8,state(0,0));paths[7]=state(450560,0);
        ChoiceStats bad=choices(paths,7);
        if(mode==1 || mode==3)assert(bad.selected==0 && bad.candidate==0);
        else assert(bad.selected>400&&bad.selected<650);
        if(mode==3)assert(healthy==0);
        std::vector<unsigned> severity;
        for(unsigned i=0;i<8;++i) {
            double q=i<2?0:i<4?112640:i<6?450560:901120;
            paths[i]=state(q,q);severity.push_back(FatTreeSwitch::paper_sglb_ar_level(FatTreeSwitch::paper_sglb_value(paths[i])));
        }
        if(mode==1)for(unsigned i=0;i<8;++i)assert(severity[i]==i/2);
        if(mode==3)for(unsigned i=0;i<8;++i)assert(severity[i]==(i<2?0:3));
        ChoiceStats severe=choices(paths,7);if(mode==1)assert(severe.selected==0);
        paths.assign(8,state(901120,901120));for(const auto& p:paths)assert(FatTreeSwitch::paper_sglb_ar_level(FatTreeSwitch::paper_sglb_value(p))==3);
        auto blocked=state(450560,0,1,0);auto busy=state(0,0,1,1);
        const double blocked_score=FatTreeSwitch::paper_sglb_value(blocked),healthy_score=FatTreeSwitch::paper_sglb_value(busy);
        if(mode<2)assert(blocked_score<healthy_score);else assert(blocked_score>healthy_score);
        // Exercise versioned feedback onset and recovery, not a different selector.
        FatTreeSwitch::PaperSglbRemoteState cached;
        assert(FatTreeSwitch::paper_sglb_accept_gcn(cached,true,0,1,0,0,1,1000,1000));
        assert(FatTreeSwitch::paper_sglb_accept_gcn(cached,true,1,1,1,3,2,15001000,15000000));
        assert(FatTreeSwitch::paper_sglb_accept_gcn(cached,true,0,1,0,0,3,30001000,30000000));
        assert(cached.remote_queue==0 && cached.version==3);
        assert(!FatTreeSwitch::paper_sglb_accept_gcn(cached,true,1,1,1,3,2,30002000,15000000));
        assert(!FatTreeSwitch::paper_sglb_emit_due(true,0,14999999,15000000));
        // Hard thresholds have no hysteresis: report, do not conceal, boundary chatter.
        unsigned changes=0;uint8_t previous=0;
        for(unsigned i=0;i<1000;++i) {
            uint8_t l=model.level(model.thresholds[0]+(i%2?1e-8:-1e-8));
            if(i)changes+=l!=previous;
            previous=l;
        }
        assert(changes==999);
        std::cout<<"CASE mode="<<mode<<" healthy_level="<<unsigned(healthy)<<" one_bad_hits="<<bad.selected
                 <<" one_bad_top4="<<bad.candidate<<" severe_hits="<<severe.selected
                 <<" severe_top4="<<severe.candidate<<" draws=4096 score_inversion="<<(blocked_score<healthy_score)
                 <<" threshold_chatter="<<changes<<" limits_expected=1 levels=";
        for(auto l:severity)std::cout<<l<<',';
        std::cout<<'\n';
    }
    std::cout<<"PASS controlled A-E, real Top4, severity/recovery and explicit ordering/chatter limitations\n";
}
