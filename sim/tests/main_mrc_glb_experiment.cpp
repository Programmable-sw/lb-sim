#include <cstdlib>
#include <iostream>
#include <set>
#include <sstream>
#include <map>
#include "eventlist.h"
#include "mrc_glb_experiment.h"
#include "datacenter/fat_tree_topology.h"
#include "datacenter/fat_tree_switch.h"
#include "rocepacket.h"
static void expect(bool b,const char* msg) {if(!b){std::cerr<<msg<<'\n';std::exit(1);}}
static std::map<std::string,std::string> fields(const std::string& line) {
    std::istringstream in(line);std::string token;std::map<std::string,std::string> result;
    while(in>>token) {auto equal=token.find('=');if(equal!=std::string::npos)result[token.substr(0,equal)]=token.substr(equal+1);}
    return result;
}
class Control : public Packet {
public:
    Control(PacketFlow& f,const Route& r,packet_type t,uint32_t d) {
        set_route(f,r,64,0);_type=t;set_dst(d);set_pathid(5);
    }
    void free() {}
    PktPriority priority() const {return PRIO_HI;}
};
int main() {
    setenv("HTSIM_CONFLICT_ROUTE_FLOWS","1",1);
    std::ostringstream trace; auto* original_output=std::cout.rdbuf(trace.rdbuf());
    srandom(13);EventList events;FatTreeTopology::set_tiers(2);
    FatTreeSwitch::_strategy=FatTreeSwitch::PAPER_SGLB;FatTreeSwitch::_pathid_only_hash=true;
    FatTreeSwitch::_ar_sticky=FatTreeSwitch::PER_PACKET;
    MrcGlbExperiment::instance().set("HG");
    FatTreeTopology topology(32,speedFromGbps(400),100000,NULL,&events,NULL,
        COMPOSITE_ECN_LB,timeFromUs(.5),timeFromUs(.5));
    FatTreeSwitch::initialize_paper_sglb(&topology,timeFromUs(.5));
    auto* leaf=dynamic_cast<FatTreeSwitch*>(topology.switches_lp[0]);
    std::ostringstream fib;
    for(auto* node:topology.switches_lp)dynamic_cast<FatTreeSwitch*>(node)->prepareConflictFib(fib);
    expect(fib.str().find("ConflictFib leaf=0 index=0 spine=")!=std::string::npos,"missing actual FIB export");
    const uint32_t dest=topology.radix_down(TOR_TIER);Route empty;
    PacketFlow fore(NULL),back(NULL);fore.set_flowid(1);back.set_flowid(101);back.set_background_traffic(true);
    std::set<PacketSink*> shared_background;
    for(const char* mode:{"H","HG","H-shadow"}) {
        MrcGlbExperiment::instance().set(mode);
        std::ostringstream same_fib;
        srandom(123);long expected_rng=random();srandom(123);
        for(auto* node:topology.switches_lp)dynamic_cast<FatTreeSwitch*>(node)->prepareConflictFib(same_fib);
        expect(random()==expected_rng,"re-export consumed protocol RNG");
        expect(same_fib.str()==fib.str(),"prepared FIB changes across modes");
        std::set<PacketSink*> fresh,retrans,controls;
        PacketSink* stable=NULL;
        for(unsigned i=0;i<128;++i) {
            for(bool rtx:{false,true}) {
                auto* p=RocePacket::newpkt(fore,empty,1,4096,rtx,false,dest);
                p->set_pathid(5);p->set_mrc_ev(5);p->set_src(0);
                (rtx?retrans:fresh).insert(leaf->getNextHop(*p,NULL)->at(0));
                expect(p->mrc_ev()==5,"GLB corrupted original EV");p->free();
            }
            for(auto type:{ROCEACK,ROCENACK,ROCEFASTCNP,ROCEEVPROBE}) {
                Control generic(fore,empty,ROCEFASTCNP,dest); Packet* p=&generic;
                if(type==ROCEACK) {
                    auto* ack=RoceAck::newpkt(fore,empty,8192,dest);
                    ack->set_delivered_psn(4097);ack->set_ts(12345);ack->set_mrc_ev(17);p=ack;
                } else if(type==ROCENACK) {
                    auto* nack=RoceNack::newpkt(fore,empty,8192,dest);
                    nack->set_missing_psn(12289);nack->set_attempt_id(3);nack->set_mrc_ev(19);p=nack;
                } else if(type==ROCEEVPROBE) {
                    p=RoceEvProbe::newpkt(fore,empty,6789,23,true,true);p->set_dst(dest);
                }
                p->set_pathid(5);auto* q=leaf->getNextHop(*p,NULL)->at(0);
                controls.insert(q);if(!stable)stable=q;
                expect(q==stable,"control packet remapped by GLB");
                if(type==ROCEACK)expect(static_cast<RoceAck*>(p)->mrc_ev()==17,"reverse ACK EV corrupted");
                if(type==ROCENACK)expect(static_cast<RoceNack*>(p)->mrc_ev()==19,"reverse NACK EV corrupted");
                if(p!=&generic)p->free();
            }
            auto* bg=RocePacket::newpkt(back,empty,1,4096,false,false,dest);bg->set_pathid(3);bg->set_src(0);
            shared_background.insert(leaf->getNextHop(*bg,NULL)->at(0));bg->free();
        }
        expect(controls.size()==1,"control instability");
        if(std::string(mode)=="HG")expect(fresh.size()>1&&retrans.size()>1,"HG did not cover fresh and retrans data");
        else expect(fresh.size()==1&&retrans.size()==1&&*fresh.begin()==stable&&*retrans.begin()==stable,"H/shadow changed EV path");
    }
    expect(shared_background.size()==1,"background true ECMP differs between modes");
    // Shadow scoring executes no selection draws. Direct route calls must preserve RNG state.
    MrcGlbExperiment::instance().set("H-shadow");
    auto* p=RocePacket::newpkt(fore,empty,1,4096,false,false,dest);p->set_pathid(5);p->set_mrc_ev(5);p->set_src(0);
    srandom(99);auto reference=random();srandom(99);leaf->getNextHop(*p,NULL);expect(random()==reference,"shadow consumed protocol RNG");p->free();
    MrcGlbExperiment::instance().mode=MrcGlbExperiment::OFF;
    std::set<PacketSink*> legacy_ack_paths;
    for(unsigned i=0;i<64;++i) {
        auto* ack=RoceAck::newpkt(fore,empty,8192,dest);ack->set_pathid(5);
        legacy_ack_paths.insert(leaf->getNextHop(*ack,NULL)->at(0));ack->free();
    }
    expect(legacy_ack_paths.size()>1,"experiment changed old GLB ACK behavior when disabled");
    std::cout.rdbuf(original_output);
    expect(trace.str().find("delivered_psn=4097 cumulative_ack=8192 echoed_ts_ps=12345")!=std::string::npos,"ACK trace lost real reverse identity");
    expect(trace.str().find("missing_psn=12289 wire_attempt=3")!=std::string::npos,"NACK trace lost wire identity");
    expect(trace.str().find("target_ev=23 request_id=6789 response=1")!=std::string::npos,"probe trace lost identity");
    expect(trace.str().find("originalEV=17 wire_attempt=-1 attempt_association=unknown")!=std::string::npos,"ACK trace fabricated a wire attempt");
    expect(trace.str().find("identity=unknown")!=std::string::npos,"generic control identity not marked unknown");
    std::map<std::string,std::map<std::string,std::string>> exported;
    std::istringstream fiblines(fib.str());std::string line;
    while(std::getline(fiblines,line)) {
        auto row=fields(line);exported[row["leaf"]+":"+row["index"]]=row;
    }
    size_t expected_rows=0;
    for(const auto& leafqueues:topology.queues_nlp_nup)for(const auto& members:leafqueues)expected_rows+=members.size();
    expect(exported.size()==expected_rows,"FIB export does not cover every physical uplink");
    std::istringstream routelines(trace.str());unsigned checked=0;
    while(std::getline(routelines,line))if(line.find("ConflictRoute ")==0) {
        auto row=fields(line);if(row["location"]!="source-up")continue;
        auto actual=exported.at(row["switch"]+":"+row["actual"]);
        expect(row["actual_spine"]==actual["spine"] && row["queue"]==actual["queue"],"route index mismatches actual physical FIB export");++checked;
    }
    expect(checked>0,"no physical routes checked against export");
    std::cout<<"PASS actual FIB fresh/retrans/control/EV-probe isolation, common background, shadow RNG and legacy preset preservation\n";
}
