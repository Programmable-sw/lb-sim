// Replay *existing* ordered model calls, not a network performance experiment.
#include "../mrc_nscc.h"
#include <iostream>
#include <sstream>
#include <map>
#include <string>
#include <cassert>
int main() {
    std::map<unsigned,MrcNscc> models;std::string line;uint64_t calls=0;
    auto formatted=[](double x){std::ostringstream s;s<<x;return s.str();};
    while(std::getline(std::cin,line)) {
        auto pos=line.find("ConflictNscc");if(pos==std::string::npos)continue;
        line=line.substr(pos);std::istringstream in(line);std::string tag,word;in>>tag;
        if(tag!="ConflictNsccConfig" && tag!="ConflictNscc")continue;
        std::map<std::string,std::string> r;
        while(in>>word) {auto eq=word.find('=');if(eq!=std::string::npos)r[word.substr(0,eq)]=word.substr(eq+1);}
        unsigned fid=std::stoul(r.at("flow_id"));
        if(tag=="ConflictNsccConfig") {
            if(!models.count(fid)) models[fid].configure(std::stoull(r.at("network_rtt_ps")),400000000000ULL,
                std::stoull(r.at("target_ps")),4096,std::stod(r.at("initial_cwnd")),0,4160);
            continue;
        }
        auto& m=models.at(fid);auto old=m.counters();
        assert(formatted(m.cwndBytes())==r.at("cwnd_before"));
        uint64_t now=std::stoull(r.at("ts_ps")),unique=std::stoull(r.at("unique_bytes"));
        uint64_t after=std::stoull(r.at("inflight_after"));
        if(r.at("call")=="ack")m.onAck(now,std::stoul(r.at("ECN")),unique,std::stoull(r.at("raw_rtt_ps")),after);
        else if(r.at("call")=="receipt")m.onReceipt(now,unique,after);
        else if(r.at("call")=="send")m.onSend(now,after-std::stoull(r.at("inflight_before")));
        else {std::cerr<<"Unsupported loss call (not present in original scene3)\n";return 2;}
        assert(formatted(m.cwndBytes())==r.at("cwnd_after"));
        assert(m.counters().quick-old.quick==std::stoull(r.at("QA")));
        assert(m.counters().multiplicative-old.multiplicative==std::stoull(r.at("MD")));
        ++calls;
        if(m.counters().quick!=old.quick) {
            auto q=m.lastQa();
            std::cout<<"ReplayQa flow_id="<<fid<<" ts_ps="<<now<<" bytePSN="<<r.at("bytePSN")
                <<" epoch_start_ps="<<q.start<<" epoch_end_ps="<<q.end
                <<" raw_achieved="<<q.rawAchieved<<" achieved="<<q.achieved<<" low_gate="<<q.gate
                <<" inflight="<<q.inflight<<" old_ignore="<<q.ignoreBytes<<" old_ignored="<<q.ignoredBytes
                <<" trigger="<<q.trigger<<" loss="<<q.loss<<" skip="<<q.skip<<" delay_ps="<<q.delay
                <<" delay_high="<<q.delayHigh<<" stale_epoch="<<q.staleEpoch
                <<" before="<<q.before<<" candidate="<<q.candidate<<" after="<<q.after
                <<" would_shrink="<<q.wouldShrink<<" actual_shrink="<<q.actualShrink<<'\n';
        }
    }
    std::cerr<<"PASS ordered exact-argument model replay, calls="<<calls<<'\n';
}
