#ifndef HTSIM_A2A_QA_AUDIT_H
#define HTSIM_A2A_QA_AUDIT_H
#include "mrc_nscc.h"
#include "mrc_glb_experiment.h"
#include <array>
#include <map>
#include <cstdlib>
#include <string>
#include <iostream>
struct A2aQaAudit {
    static bool enabled() {
        static bool requested=std::getenv("HTSIM_A2A_QA_AGGREGATE") &&
            std::string(std::getenv("HTSIM_A2A_QA_AGGREGATE"))=="1";
        return requested && MrcGlbExperiment::instance().enabled();
    }
    static unsigned round(uint32_t id) { return id ? (id-1)/16256+1 : 0; }
    typedef std::array<uint64_t,32> Masks;
    static std::map<std::pair<unsigned,uint64_t>,Masks>& bins() {
        static std::map<std::pair<unsigned,uint64_t>,Masks> b;return b;
    }
    static void add(uint32_t id,uint64_t start,uint64_t end,unsigned mask) {
        if(!enabled() || !id || id>65024)return;
        while(start<end) {
            uint64_t bin=start/100000000,stop=std::min(end,(bin+1)*100000000);
            bins()[{round(id),bin}][mask]+=stop-start;start=stop;
        }
    }
    static void dump() {
        if(!enabled())return;
        std::cout<<"A2aAuditLimits pfc_edges_total="<<pfcEdges()<<" pfc_edges_emitted="<<std::min(pfcEdges(),uint64_t(1000000))<<'\n';
        for(const auto& b:bins())for(unsigned m=0;m<32;++m)if(b.second[m])
            std::cout<<"A2aWaitBin round="<<b.first.first<<" bin="<<b.first.second
                <<" mask="<<m<<" ps="<<b.second[m]<<'\n';
    }
    static uint64_t& pfcEdges() { static uint64_t n=0;return n; }
    static void pfc(const std::string& port,unsigned pg,uint64_t now,bool pause,bool actual=false) {
        if(enabled() && pfcEdges()++<1000000)
            std::cout<<"A2aPfcEdge port="<<port<<" pg="<<pg<<" time_ps="<<now<<" pause="<<pause
                <<" stage="<<(actual?"received":"request")<<'\n';
    }
    static void background(uint32_t id,uint32_t leaf,uint32_t entropy,uint32_t index,uint32_t spine) {
        if(!enabled())return;
        static std::map<uint32_t,uint64_t> paths;
        uint64_t key=(uint64_t(leaf)<<32)|(uint64_t(index)<<16)|spine;
        auto p=paths.emplace(id,key);
        if(p.second)std::cout<<"A2aBackgroundRoute flow_id="<<id<<" leaf="<<leaf
            <<" entropy="<<entropy<<" index="<<index<<" spine="<<spine<<'\n';
        else if(p.first->second!=key) {std::cerr<<"A2A background ECMP path changed\n";std::abort();}
    }
};
struct A2aQaFlow {
    uint64_t start_ps=0,end_ps=0,last=0,qa_count=0,md_count=0;
    double cut_bytes=0,reference=0;
    uint32_t id=0;unsigned mask=0;
    bool active=false,post_active=false,last_active=false;
    bool other_data=false;
    uint64_t post_other_data_ps=0;
    uint64_t post_md_mixed=0;
    A2aQaAudit::Masks masks{},post{},last_post{};
    MrcNscc::QaObservation last_qa;
    uint64_t psn_release=0,pfc_release=0,first_cwnd_idle=0,last_cwnd_idle=0;
    uint64_t psn=0,feedback_ts=0,cack=0;
    uint32_t ev=UINT32_MAX,path=UINT32_MAX;
    void start(uint64_t now,uint32_t flow=0) { start_ps=last=now;id=flow;active=true; }
    void advance(uint64_t now) {
        if(!active || now<last)return;
        uint64_t dt=now-last;masks[mask]+=dt;A2aQaAudit::add(id,last,now,mask);
        if(post_active)post[mask]+=dt;
        if(post_active && (mask&1) && !(mask&(2|4|16)) && (mask&8) && other_data)post_other_data_ps+=dt;
        if(last_active) {
            last_post[mask]+=dt;
            if(mask==1 && dt) {
                if(!first_cwnd_idle)first_cwnd_idle=last;
                last_cwnd_idle=now;
            }
        }
        last=now;
    }
    void transition(uint64_t now,unsigned next) {
        if(!active)return;
        if(next!=mask)advance(now);
        mask=next;
        if(qa_count) {
            if(!psn_release && !(mask&2))psn_release=now;
            if(!pfc_release && !(mask&4))pfc_release=now;
        }
    }
    void model(uint64_t now,const MrcNscc::QaObservation& q,bool qa,uint64_t md,double cwnd,
               double maxCwnd=std::numeric_limits<double>::infinity()) {
        if(!active)return;
        advance(now);md_count+=md;
        if(post_active)post_md_mixed+=md;
        if(qa) {
            ++qa_count;
            if(q.wouldShrink || q.actualShrink || qa_count==1) {
                last_qa=q;last_post={};psn_release=pfc_release=first_cwnd_idle=last_cwnd_idle=0;
                last_active=q.actualShrink;
            }
            if(q.actualShrink) {cut_bytes+=q.before-q.after;post_active=true;reference=std::max(reference,q.before);}
        }
        if(post_active && cwnd>=std::min(reference,maxCwnd)) {post_active=false;reference=0;}
        if(last_active && cwnd>=std::min(last_qa.before,maxCwnd))last_active=false;
    }
    void finish(uint64_t now) {if(active){advance(now);end_ps=now;active=false;}}
};
#endif
