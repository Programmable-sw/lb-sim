#ifndef HTSIM_FABRIC_AUDIT_H
#define HTSIM_FABRIC_AUDIT_H
// Passive observation only. Never schedules events, draws randomness, or
// calls transport eligibility functions (which can mutate retry queues).
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <map>
#include <string>
#include <vector>
#include <ostream>
#include <utility>
#include "a2a_qa_audit.h"
#include "dual_loop_audit.h"

class FabricAudit {
public:
    static bool enabled() {
        static const bool on = std::getenv("HTSIM_FABRIC_AUDIT") &&
            std::string(std::getenv("HTSIM_FABRIC_AUDIT")) == "1";
        return on;
    }
    static FabricAudit& instance() { static FabricAudit audit; return audit; }
    static bool queueEnabled() {
        static const bool on=std::getenv("HTSIM_CONFLICT_PORT_AUDIT") &&
            std::string(std::getenv("HTSIM_CONFLICT_PORT_AUDIT"))=="1";
        return on;
    }
    static const uint64_t BIN_PS = 100000000; // 100us, split by arithmetic only
    struct Bin {
        uint64_t xoff=0, xon=0, request_ps=0, paused_ps=0, blocked_ps=0, idle_blocked_ps=0, data_bytes=0, pending_idle_ps=0;
    };
    struct Pg {
        uint64_t last=0, request_start=0, episodes=0, resumes=0, refresh=0;
        uint64_t request_ps=0, paused_ps=0, blocked_ps=0, idle_blocked_ps=0;
        uint64_t peak_used=0, min_xoff=UINT64_MAX;
        bool request=false, paused=false, blocked=false, idle_blocked=false;
        bool pending_idle=false;uint64_t pending_idle_ps=0;
        std::map<uint64_t,Bin> bins;
        std::vector<std::array<uint64_t,4> > samples; // xoff,xon,used,threshold
    };
    struct Delay {
        uint64_t n=0, sum=0, max=0;
        std::array<uint64_t,32> hist{};
        void add(uint64_t value) {
            ++n; sum+=value; max=std::max(max,value);
            unsigned i=0; for(uint64_t v=value; v>1 && i<31; v>>=1) ++i;
            ++hist[i];
        }
    };
    struct Port {
        std::string name, kind, direction;
        std::array<Pg,8> pg;
        uint64_t data_bytes=0, data_packets=0, startup_holes=0;
        Delay ack_wait, gcn_wait, gcn_generation_to_service;
    };
    std::map<const void*,Port> ports;
    struct QueueBin {uint64_t area=0,peak=0,ecn=0;};
    struct QueueStats {uint64_t bytes=0,last=0,area=0,peak=0,ecn=0;std::map<uint64_t,QueueBin> bins;};
    std::map<std::pair<const void*,unsigned>,QueueStats> queue_stats;
    void integrateQueue(QueueStats& q,uint64_t now) {
        uint64_t t=q.last;
        while(t<now && q.bytes) {
            uint64_t b=t/BIN_PS,end=std::min(now,(b+1)*BIN_PS),area=q.bytes*(end-t);
            auto& bin=q.bins[b];bin.area+=area;bin.peak=std::max(bin.peak,q.bytes);q.area+=area;t=end;
        }
        q.last=now;
    }
    void queueChange(const void* id,const std::string& name,unsigned pg,uint64_t now,int64_t delta,bool ecn) {
        DualLoopAudit::instance().queue(label(name),pg,now,delta,ecn);
        port(id,name);auto& q=queue_stats[std::make_pair(id,pg)];integrateQueue(q,now);
        q.bytes=delta>=0?q.bytes+uint64_t(delta):q.bytes-uint64_t(-delta);
        q.peak=std::max(q.peak,q.bytes);q.ecn+=ecn;
        auto& bin=q.bins[now/BIN_PS];bin.peak=std::max(bin.peak,q.bytes);bin.ecn+=ecn;
    }
    std::map<const void*,std::pair<const void*,uint64_t> > controls;

    static std::string label(const std::string& raw) {
        size_t a=raw.find("LS"), b=raw.find("US"), c=raw.find("SRC");
        size_t p=std::min(a,std::min(b,c));
        std::string value=p==std::string::npos ? raw : raw.substr(p);
        for(char& ch:value) if(ch==' ' || ch=='\t') ch='_';
        return value;
    }
    Port& port(const void* id,const std::string& raw) {
        Port& p=ports[id];
        if(p.name.empty()) {
            p.name=label(raw);
            p.kind=(p.name.find("SRC")!=std::string::npos || p.name.find("DST")!=std::string::npos) ? "nic" : "fabric";
            p.direction=p.name.find("SRC")==0 ? "nic-leaf" :
                p.name.find("DST")!=std::string::npos ? "leaf-nic" :
                p.name.find("LS")==0 ? "leaf-spine" : "spine-leaf";
        }
        return p;
    }
    static void integrate(Pg& p,uint64_t now) {
        uint64_t start=p.last;
        while(start<now && (p.request||p.paused||p.blocked||p.idle_blocked||p.pending_idle)) {
            uint64_t bin=start/BIN_PS, end=std::min(now,(bin+1)*BIN_PS), dt=end-start;
            Bin& b=p.bins[bin];
            if(p.request) {p.request_ps+=dt;b.request_ps+=dt;}
            if(p.paused) {p.paused_ps+=dt;b.paused_ps+=dt;}
            if(p.blocked) {p.blocked_ps+=dt;b.blocked_ps+=dt;}
            if(p.idle_blocked) {p.idle_blocked_ps+=dt;b.idle_blocked_ps+=dt;}
            if(p.pending_idle) {p.pending_idle_ps+=dt;b.pending_idle_ps+=dt;}
            start=end;
        }
        p.last=now;
    }
    void state(const void* id,const std::string& name,unsigned pg,uint64_t now,
               bool paused,bool backlog,bool idle) {
        Pg& p=port(id,name).pg.at(pg);
        bool blocked=paused&&backlog, idle_blocked=blocked&&idle;
        bool pending_idle=A2aQaAudit::enabled()&&backlog&&idle;
        if(p.paused!=paused)A2aQaAudit::pfc(port(id,name).name,pg,now,paused,true);
        if(p.paused==paused && p.blocked==blocked && p.idle_blocked==idle_blocked && p.pending_idle==pending_idle) return;
        integrate(p,now);p.paused=paused;p.blocked=blocked;p.idle_blocked=idle_blocked;
        p.pending_idle=pending_idle;
    }
    void xoff(const void* id,const std::string& name,unsigned pg,uint64_t now,uint64_t used,uint64_t threshold) {
        Pg& p=port(id,name).pg.at(pg);integrate(p,now);
        if(p.request) {++p.refresh;return;}
        p.request=true;p.request_start=now;++p.episodes;++p.bins[now/BIN_PS].xoff;
        A2aQaAudit::pfc(port(id,name).name,pg,now,true);
        p.peak_used=std::max(p.peak_used,used);p.min_xoff=std::min(p.min_xoff,threshold);
        if(p.samples.size()<8) p.samples.push_back({{now,UINT64_MAX,used,threshold}});
    }
    void xon(const void* id,const std::string& name,unsigned pg,uint64_t now) {
        Pg& p=port(id,name).pg.at(pg);integrate(p,now);
        if(!p.request)return;
        p.request=false;++p.resumes;++p.bins[now/BIN_PS].xon;
        A2aQaAudit::pfc(port(id,name).name,pg,now,false);
        for(auto& s:p.samples) if(s[0]==p.request_start) s[1]=now;
    }
    void data(const void* id,const std::string& name,unsigned pg,uint64_t now,uint64_t bytes,uint64_t duration=0,bool background=false) {
        if(duration)DualLoopAudit::instance().service(label(name),pg,now-duration,now,bytes,background);
        Port& p=port(id,name);p.data_bytes+=bytes;++p.data_packets;p.pg.at(pg).bins[now/BIN_PS].data_bytes+=bytes;
    }
    void control_enqueue(const void* packet,const void* id,const std::string& name,uint64_t now,bool stranded) {
        port(id,name).startup_holes+=stranded;controls[packet]={id,now};
    }
    void control_start(const void* packet,const void* id,const std::string& name,uint64_t now,bool gcn,uint64_t generated) {
        auto i=controls.find(packet);if(i==controls.end())return;
        if(gcn&&DualLoopAudit::enabled())std::cout<<"DualGcnService port="<<label(name)<<" generated_ps="<<generated<<" enqueue_ps="<<i->second.second<<" start_ps="<<now<<'\n';
        Port& p=port(id,name);
        (gcn?p.gcn_wait:p.ack_wait).add(now-i->second.second);
        if(gcn && now>=generated)p.gcn_generation_to_service.add(now-generated);
        controls.erase(i);
    }
    void dump(std::ostream& out,uint64_t now) {
        if(!enabled())return;
        DualLoopAudit::instance().dump(out,now);
        out << "FabricAuditConfig bin_ps="<<BIN_PS<<" pause_time=upstream-received blocked=paused-and-pending idle_blocked=paused-pending-and-idle\n";
        for(auto& item:queue_stats) {
            auto& q=item.second;integrateQueue(q,now);const auto& p=ports[item.first.first];
            out<<"ConflictPortQueue port="<<p.name<<" direction="<<p.direction<<" pg="<<item.first.second
                <<" area_byte_ps="<<q.area<<" peak_bytes="<<q.peak<<" ecn="<<q.ecn<<'\n';
            for(const auto& b:q.bins)
                out<<"ConflictPortQueueBin port="<<p.name<<" direction="<<p.direction<<" pg="<<item.first.second
                    <<" bin="<<b.first<<" area_byte_ps="<<b.second.area<<" peak_bytes="<<b.second.peak<<" ecn="<<b.second.ecn<<'\n';
        }
        for(auto& item:ports) {
            Port& p=item.second;
            out<<"AuditPort port="<<p.name<<" kind="<<p.kind<<" direction="<<p.direction
               <<" data_bytes="<<p.data_bytes<<" data_packets="<<p.data_packets<<" startup_holes="<<p.startup_holes<<'\n';
            for(unsigned g=0;g<8;++g) {
                Pg& q=p.pg[g];integrate(q,now);
                if(A2aQaAudit::enabled() && p.direction=="nic-leaf" && g==3) {
                    out<<"A2aNicIdle port="<<p.name<<" pending_idle_ps="<<q.pending_idle_ps<<'\n';
                    for(const auto& b:q.bins)if(b.second.pending_idle_ps)
                        out<<"A2aNicIdleBin port="<<p.name<<" bin="<<b.first<<" ps="<<b.second.pending_idle_ps<<'\n';
                }
                if(!q.episodes&&!q.paused_ps&&!q.blocked_ps&&!q.request_ps)continue;
                out<<"AuditPfc port="<<p.name<<" kind="<<p.kind<<" direction="<<p.direction<<" pg="<<g
                   <<" episodes="<<q.episodes<<" resumes="<<q.resumes<<" refresh="<<q.refresh
                   <<" request_ps="<<q.request_ps<<" paused_ps="<<q.paused_ps<<" blocked_ps="<<q.blocked_ps
                   <<" idle_blocked_ps="<<q.idle_blocked_ps<<" trigger_peak_bytes="<<q.peak_used
                   <<" min_xoff_bytes="<<(q.min_xoff==UINT64_MAX?0:q.min_xoff)<<'\n';
                for(auto& b:q.bins)out<<"AuditPfcBin port="<<p.name<<" kind="<<p.kind<<" direction="<<p.direction
                    <<" pg="<<g<<" bin="<<b.first<<" xoff="<<b.second.xoff<<" xon="<<b.second.xon
                    <<" request_ps="<<b.second.request_ps<<" paused_ps="<<b.second.paused_ps
                    <<" blocked_ps="<<b.second.blocked_ps<<" idle_blocked_ps="<<b.second.idle_blocked_ps<<'\n';
                for(auto& s:q.samples)out<<"AuditPfcSample port="<<p.name<<" pg="<<g<<" xoff_ps="<<s[0]
                    <<" xon_ps="<<s[1]<<" used="<<s[2]<<" xoff_bytes="<<s[3]<<'\n';
            }
            const Delay* ds[]={&p.ack_wait,&p.gcn_wait,&p.gcn_generation_to_service};
            const char* names[]={"ack_queue_wait","gcn_queue_wait","gcn_generation_to_service"};
            for(unsigned k=0;k<3;++k)if(ds[k]->n) {
                out<<"AuditDelay port="<<p.name<<" kind="<<p.kind<<" metric="<<names[k]
                   <<" n="<<ds[k]->n<<" sum_ps="<<ds[k]->sum<<" max_ps="<<ds[k]->max<<" hist=";
                for(auto h:ds[k]->hist)out<<h<<',';
                out<<'\n';
            }
            for(unsigned g=0;g<8;++g)for(auto& b:p.pg[g].bins)if(b.second.data_bytes)
                out<<"AuditDataBin port="<<p.name<<" kind="<<p.kind<<" pg="<<g<<" bin="<<b.first<<" bytes="<<b.second.data_bytes<<'\n';
        }
    }
};
#endif
