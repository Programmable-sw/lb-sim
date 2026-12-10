#include <array>
#include <deque>
#include <map>
#include <algorithm>
#include "compositequeue.h"
#include "ndp.h"
#include "pipe.h"
#include "queue.h"
#include "network_timing.h"
#include "ops_random_entropy.h"
#include "pair_keys.h"
#include "pooled_event.h"
#include "direct_schedule.h"
#include "study_workloads.h"
#include <iomanip>
#include <memory>

namespace {
using Callback=std::function<void()>;
constexpr auto MSS=pretrim::NETWORK_PAYLOAD_BYTES, WIRE=pretrim::NETWORK_DATA_WIRE_BYTES;
constexpr auto LINK=400000000000ULL;
constexpr uint64_t ring_capacity=512*1024;
// Before the first ACK, native NDP waits 20 ms to retry a lost opening window.
constexpr uint32_t horizon_us=100000;
std::map<flowid_t,uint64_t> flow_bytes;
using PathList=std::array<Route,8>;
const auto prop=timeFromNs(1000);

class SwitchQueue : public CompositeQueue {
public:
    explicit SwitchQueue(EventList& e): CompositeQueue(LINK,8*WIRE,e,nullptr) {
        _ratio_high=10; _ratio_low=1; setRTS(true);
    }
};
class SourceQueue : public PriorityQueue {
public:
    uint64_t retx_bytes=0;
    explicit SourceQueue(EventList& e): PriorityQueue(LINK,20*1024*1024,e,nullptr) {}
    void receivePacket(Packet& p) override {
        if (p.type()==NDP && !p.header_only()) {
            auto& data=static_cast<NdpPacket&>(p);
            if (data.retransmitted())
                retx_bytes+=std::min<uint64_t>(MSS,flow_bytes.at(data.flow_id())-(data.seqno()-1));
        }
        PriorityQueue::receivePacket(p);
    }
};
class Fabric {
    struct Link { std::unique_ptr<Queue> q; std::unique_ptr<Pipe> pipe; };
    EventList& ev;
    std::map<std::pair<int,int>,Link> links;
public:
    explicit Fabric(EventList& e):ev(e){}
    void add_link(Route& r,int from,int to) {
        auto& link=links[{from,to}];
        if (!link.q) {
            if (from<64) link.q=std::make_unique<SourceQueue>(ev);
            else link.q=std::make_unique<SwitchQueue>(ev);
            link.pipe=std::make_unique<Pipe>(prop,ev);
        }
        r.push_back(link.q.get()); r.push_back(link.pipe.get());
    }
    void path(Route& r,int src,int dst,int spine) {
        int a=64+src/8,b=64+dst/8,core=72+spine;
        add_link(r,src,a);
        if (a != b) { add_link(r,a,core); add_link(r,core,b); }
        add_link(r,b,dst);
        r.set_path_id(spine,8);
    }
    struct Stats { uint64_t trims=0,bounces=0,drops=0,retx=0; bool empty=true; };
    Stats stats() const {
        Stats v;
        for(const auto& item:links) {
            auto* q=item.second.q.get();
            v.empty &= q->queuesize()==0;
            if(auto* sw=dynamic_cast<SwitchQueue*>(q)) {
                v.trims+=sw->num_stripped(); v.bounces+=sw->num_bounced(); v.drops+=sw->num_drops();
            } else v.retx+=static_cast<SourceQueue*>(q)->retx_bytes;
        }
        return v;
    }
};
class PairedSource : public NdpSrc {
    pretrim::OpsRandomEntropy rng;
    std::array<int,8> index{};
    Callback sent;
    bool fixed;
    const uint64_t message_bytes;
public:
    PairedSource(EventList& e,int seed,int s,int d,int key,bool pinned,uint64_t bytes,Callback cb)
        :NdpSrc(nullptr,nullptr,e),rng(seed,key,s,d),sent(std::move(cb)),fixed(pinned),message_bytes(bytes){}
    void bind_paths(const PathList& paths) {
        // set_paths shuffles route copies. Identify the physical spine by its egress queue.
        for (int spine=0;spine<8;++spine) {
            auto i=std::find_if(_paths.begin(),_paths.end(),[&](const Route* r){return r->at(2)==paths[spine].at(2);});
            if (i==_paths.end()) throw std::logic_error("missing spine");
            index[spine]=i-_paths.begin();
        }
    }
    int choose_route() override { return fixed ? 0 : index[rng.next().path]; }
    void processAck(const NdpAck& ack) override {
        NdpSrc::processAck(ack);
        if (_last_acked>=message_bytes && sent) { auto fn=std::move(sent); fn(); }
    }
};
struct Host {
    struct Frame { uint64_t memory; Callback done; };
    EventList& ev;
    const int nic, fault_rate;
    const simtime_picosec fault_end;
    uint64_t used=0,rejects=0,unique=0;
    std::deque<Frame> ring;
    Host(EventList& e,int id,int rate,uint32_t end_us):ev(e),nic(id),fault_rate(rate),fault_end(timeFromUs(end_us)){}
    bool admit(uint64_t memory,Callback done) {
        if (used+memory>ring_capacity) { ++rejects; return false; }
        used+=memory; ring.push_back({memory,std::move(done)});
        if (ring.size()==1) service();
        return true;
    }
    void service() {
        auto rate=nic==56 && ev.now()>=timeFromUs(50U) && ev.now()<fault_end?fault_rate:400;
        auto delay=ring.front().memory*8000/rate;
        pretrim::PooledEvent::schedule(ev,ev.now()+delay,[this](){
            auto frame=std::move(ring.front()); ring.pop_front(); used-=frame.memory;
            frame.done(); if (!ring.empty()) service();
        });
    }
};
class Sink : public NdpSink {
    Host& host;
    Callback received;
    const uint64_t message_bytes;
    std::vector<bool> accepted;
    uint64_t consumed=0;
    int forced_rejects;
public:
    Sink(NdpPullPacer* pacer,Host& h,uint64_t bytes,Callback cb,bool test):
        NdpSink(pacer),host(h),received(std::move(cb)),message_bytes(bytes),accepted(pretrim::packet_count(bytes)),forced_rejects(test?2:0){}
    void receivePacket(Packet& p) override {
        if (p.type()==NDP && !p.header_only()) {
            auto& data=static_cast<NdpPacket&>(p);
            auto ix=(data.seqno()-1)/MSS;
            if (!accepted.at(ix)) {
                if (ix==0 && forced_rejects>0) {
                    --forced_rejects; ++host.rejects; p.free(); return;
                }
                auto useful=std::min<uint64_t>(MSS,message_bytes-(data.seqno()-1));
                if (!host.admit(p.size(),[this,useful](){
                    consumed+=useful; host.unique+=useful;
                    if (consumed==message_bytes) { auto fn=std::move(received); fn(); }
                })) { p.free(); return; }
                accepted[ix]=true;
            }
        }
        // Transport feedback starts on successful NIC admission. Host DMA proceeds independently.
        NdpSink::receivePacket(p);
    }
};
struct Flow {
    const uint64_t bytes;
    PairedSource source;
    Sink sink;
    PathList out,back,out_return,back_return;
    Flow(EventList& e,Fabric& fabric,NdpPullPacer& pacer,Host& host,
         int id,int seed,int s,int d,int key,uint64_t size,Callback sent,Callback received,bool test,bool fixed):
        bytes(size),source(e,seed,s,d,key,fixed,size,std::move(sent)),sink(&pacer,host,size,std::move(received),test) {
        std::vector<const Route*> fw,rv;
        const int path_count=fixed ? 1 : 8;
        for(int sp=0;sp<path_count;++sp) {
            fabric.path(out[sp],s,d,sp); fabric.path(out_return[sp],d,s,sp);
            fabric.path(back[sp],d,s,sp); fabric.path(back_return[sp],s,d,sp);
            out[sp].set_reverse(&out_return[sp]); back[sp].set_reverse(&back_return[sp]);
            fw.push_back(&out[sp]); rv.push_back(&back[sp]);
        }
        source.set_flowid(id+1); source.set_dst(d); sink.set_src(s);
        source.set_flowsize(bytes); source.setCwnd(15*MSS);
        source.connect(nullptr,nullptr,sink,e.now());
        source.set_paths(&fw); sink.set_paths(&rv);
        if (!fixed) source.bind_paths(out);
    }
};
}

int main(int argc,char** argv) {
    if (argc!=4) return 2;
    std::string mode=argv[1];
    bool test=mode=="ndp-selftest";
    bool single=mode=="single10";
    bool incast=mode=="incast-victim";
    const bool moe64=mode=="moe64";
    if (!moe64 && !test && !single && !incast && mode!="strict8") return 2;
    int seed=std::stoi(argv[2]),rate=std::stoi(argv[3]);
    if (rate<=0 || rate>400) return 2;
    srandom(seed); srand48(seed);
    auto& ev=EventList::getTheEventList();
    EventList::setEndtime(timeFromUs(horizon_us));
    Packet::set_packet_size(MSS);
    NdpSrc::setRouteStrategy(SCATTER_RANDOM); NdpSink::setRouteStrategy(SCATTER_RANDOM);
    NdpSrc::setPathEntropySize(8); NdpSrc::setMinRTO(1000);
    NdpRtxTimerScanner scanner(timeFromUs(9U),ev);
    Fabric fabric(ev);
    std::vector<std::unique_ptr<Host>> hosts;
    std::vector<std::unique_ptr<NdpPullPacer>> pacers;
    std::vector<std::unique_ptr<Flow>> flows;
    for(int i=0;i<64;++i) {
        hosts.emplace_back(new Host(ev,i,rate,incast ? 250U : horizon_us));
        pacers.emplace_back(new NdpPullPacer(ev,LINK,0.99));
    }
    uint64_t expected_bytes=0;
    int sent=0,received=0,next_id=0;
    auto submit=[&](study::Qp q,Callback on_ack) {
        flow_bytes.emplace(q.id+1,q.bytes);
        expected_bytes+=q.bytes;
        auto log=[&,q](const char* event){
            std::cout << std::fixed << std::setprecision(6) << "{\"event\":\"" << event
                      << "\",\"time_us\":" << timeAsUs(ev.now()) << ",\"id\":" << q.id
                      << ",\"src\":" << q.src << ",\"dst\":" << q.dst << ",\"bytes\":" << q.bytes << "}\n";
        };
        log("submit");
        flows.emplace_back(new Flow(ev,fabric,*pacers[q.dst],*hosts[q.dst],q.id,seed,q.src,q.dst,q.key,q.bytes,
            [&,on_ack](){ ++sent; if(on_ack) on_ack(); },[&,log](){ ++received; log("consumed"); },
            test,single || incast));
        scanner.registerNdp(flows.back()->source);
    };
    std::vector<std::unique_ptr<astra_rdma::DirectSchedule>> groups;
    if (test) submit({0,0,2,0,0,1U<<20},{});
    else if (single) {
        for (int id=0;id<10;++id) submit({id,0,56,id,0,3U<<20},{});
    } else if (incast) {
        for (auto q:study::incast_qps())
            pretrim::PooledEvent::schedule(ev,timeFromNs(q.start_ns),[&,q](){submit(q,{});});
    } else {
        const int group_count=moe64?1:2;
        for(int group=0;group<group_count;++group) {
            groups.emplace_back(new astra_rdma::DirectSchedule(64/group_count,8,true,[&,group,group_count](int s,int d){
                const int src=group_count*s+group,dst=group_count*d+group;
                study::Qp q{next_id++,src,dst,moe64?64*src+dst:pair_key(src,dst,0),0,moe64?study::moe64_bytes(src,dst):1U<<20};
                pretrim::PooledEvent::schedule(ev,ev.now()+timeFromNs(10U),[&,group,s,q](){
                    submit(q,[&,group,s](){groups[group]->sent(s);});
                });
            }));
        }
        for(auto& group:groups) group->start();
    }
    while(ev.doNextEvent()) {}
    uint64_t unique=0,rejects=0,pulls=0,nacks=0;
    auto q=fabric.stats();
    bool drained=q.empty;
    for(const auto& h:hosts) { unique+=h->unique; rejects+=h->rejects; drained &= h->used==0 && h->ring.empty(); }
    for(const auto& f:flows) {
        pulls+=f->source._implicit_pulls+f->source._pulls_received;
        nacks+=f->source._nacks_received;
        drained &= f->source._last_acked>=f->bytes && f->source._sent_times.empty();
    }
    const int expected_flows=test ? 1 : single ? 10 : incast ? 21 : moe64 ? 4032 : 1984;
    bool valid=drained && unique==expected_bytes && sent==expected_flows && received==expected_flows;
    if (test) valid=valid && rejects==2 && NdpSrc::_global_rto_count>=2;
    std::cout << std::boolalpha << "{\"event\":\"ndp_summary\",\"delivered_unique_bytes\":" << unique
        << ",\"final_drained\":" << drained << ",\"reliable_delivery\":" << valid << ",\"run_valid\":" << valid
        << ",\"trimmed_packets\":" << q.trims << ",\"nack_events\":" << nacks << ",\"pull_credits\":" << pulls
        << ",\"nic56_pull_rate_gbps\":" << 396 << ",\"rto_events\":" << NdpSrc::_global_rto_count
        << ",\"retransmit_bytes\":" << q.retx << ",\"header_drops\":" << q.drops
        << ",\"header_bounces\":" << q.bounces << ",\"rx_rejects\":" << rejects
        << ",\"fabric_pause_link_us\":null}\n";
    std::cout << "{\"event\":\"verified_run\",\"valid\":" << valid << "}\n";
    return valid?0:1;
}
