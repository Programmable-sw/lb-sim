#ifndef HTSIM_DUAL_LOOP_AUDIT_H
#define HTSIM_DUAL_LOOP_AUDIT_H
#include <algorithm>
#include <cstdlib>
#include <iostream>
#include <map>
#include <string>
#include <tuple>
// Passive, experiment-only: no events, eligibility queries or RNG calls.
struct DualLoopAudit {
    static bool enabled() {static bool on=[]{const char* e=std::getenv("HTSIM_DUAL_LOOP_AUDIT");return e&&std::string(e)=="1";}();return on;}
    static bool syncEnabled() {static bool on=[]{const char* e=std::getenv("HTSIM_GLB_SYNC_AUDIT");return e&&std::string(e)=="1";}();return on;}
    static DualLoopAudit& instance(){static DualLoopAudit a;return a;}
    static const uint64_t BIN=1000000; // 1us
    struct Service {uint64_t busy_ps=0;double bytes=0;};
    struct QBin {uint64_t area=0,peak=0,ecn=0;};
    struct Queue {uint64_t bytes=0,last=0,area=0,edges=0,hot_start=0;bool marked=false;std::map<uint64_t,QBin> bins;};
    std::map<std::tuple<std::string,uint64_t,bool>,Service> services;
    std::map<std::string,Queue> queues;
    static bool fabric(const std::string& p){return p.find("US")==0&&p.find("->LS_4(0)")!=std::string::npos;}
    static bool source(const std::string& p){return p.find("SRC0->")==0||p.find("SRC1->")==0||p.find("SRC2->")==0||p.find("SRC3->")==0;}
    void service(const std::string& p,unsigned pg,uint64_t start,uint64_t end,uint64_t bytes,bool bg) {
        if(!enabled()||pg!=3||(!fabric(p)&&!source(p))||end<=start)return;
        for(uint64_t t=start;t<end;) {
            uint64_t stop=std::min(end,(t/BIN+1)*BIN);auto& s=services[{p,t/BIN,bg}];
            s.busy_ps+=stop-t;s.bytes+=double(bytes)*double(stop-t)/double(end-start);t=stop;
        }
    }
    static unsigned level(uint64_t q){return q>409600?3:q>102400?2:q>4160?1:0;}
    void integrate(Queue& q,uint64_t now) {
        for(uint64_t t=q.last;t<now&&q.bytes;) {
            uint64_t stop=std::min(now,(t/BIN+1)*BIN);auto& b=q.bins[t/BIN];
            b.area+=q.bytes*(stop-t);q.area+=q.bytes*(stop-t);b.peak=std::max(b.peak,q.bytes);t=stop;
        }q.last=now;
    }
    void queue(const std::string& p,unsigned pg,uint64_t now,int64_t delta,bool ecn) {
        if(!enabled()||pg!=3||!fabric(p))return;
        auto& q=queues[p];integrate(q,now);uint64_t before=q.bytes;
        q.bytes=delta>=0?q.bytes+uint64_t(delta):q.bytes-uint64_t(-delta);
        // Observation landmarks for the frozen100/400KiB experiment only.
        // No effect on ECN/PFC or scoring; do not confuse wire queue with MMU occupancy.
        if (before<102400 && q.bytes>=102400)q.hot_start=now;
        if (syncEnabled() && ((before<102400)!=(q.bytes<102400) || (before<409600)!=(q.bytes<409600)))
            std::cout<<"SyncQueueCross port="<<p<<" time_ps="<<now<<" before="<<before<<" after="<<q.bytes<<'\n';
        auto& b=q.bins[now/BIN];b.peak=std::max(b.peak,q.bytes);b.ecn+=ecn;
        if(ecn&&!q.marked){q.marked=true;std::cout<<"DualEcnFirst port="<<p<<" time_ps="<<now<<" queue_bytes="<<q.bytes<<'\n';}
        if(level(before)!=level(q.bytes)&&q.edges++<256)
            std::cout<<"DualQueueEdge port="<<p<<" time_ps="<<now<<" before="<<before<<" after="<<q.bytes<<" ecn="<<ecn<<'\n';
    }
    void snapshot(std::ostream& o, unsigned spine, unsigned dst) const {
        auto i=queues.find("US"+std::to_string(spine)+"->LS_"+std::to_string(dst)+"(0)");
        o<<" wire_q="<<(i==queues.end()?0:i->second.bytes)
         <<" hot_start_ps="<<(i==queues.end()?0:i->second.hot_start);
    }
    void dump(std::ostream& o,uint64_t now) {
        if(!enabled())return;
        for(auto& x:queues){integrate(x.second,now);for(auto& b:x.second.bins)
            o<<"DualQueue port="<<x.first<<" bin="<<b.first<<" area="<<b.second.area<<" peak="<<b.second.peak<<" ecn="<<b.second.ecn<<'\n';}
        for(auto& x:services)o<<"DualService port="<<std::get<0>(x.first)<<" bin="<<std::get<1>(x.first)
            <<" background="<<std::get<2>(x.first)<<" busy_ps="<<x.second.busy_ps<<" bytes="<<x.second.bytes<<'\n';
    }
};
#endif
