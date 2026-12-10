#include "backend.h"
#include "direct_schedule.h"
#include "linear_schedule.h"
#include "study_workloads.h"
#include <iomanip>
#include <iostream>
#include <memory>
#include <vector>

template<class Schedule,class MakeSchedule>
int simulate(astra_rdma::Backend& network,int lanes,MakeSchedule make_schedule,int groups=2) {
 const int ranks=64/groups;
 uint64_t submitted=0,acked=0,delivered=0;
 std::vector<std::unique_ptr<Schedule>> schedules;
 auto log=[&](const char* event,uint64_t token,int src,int dst,uint64_t bytes){
  std::cout<<std::fixed<<std::setprecision(6)<<"{\"event\":\""<<event<<"\",\"time_us\":"<<network.now_ps()/1e6
           <<",\"message\":"<<token<<",\"src_nic\":"<<src<<",\"dst_nic\":"<<dst<<",\"bytes\":"<<bytes<<"}\n";
 };
 for(int group=0;group<groups;++group){
  schedules.push_back(make_schedule([&,group](int s,int d){
   const int src=group+s*groups,dst=group+d*groups;
   const uint64_t bytes=groups==1?study::moe64_bytes(src,dst):(1U<<20)/lanes;
   struct Pending {int tx,rx;};
   auto pending=std::make_shared<Pending>(Pending{lanes,lanes});
   for(int lane=0;lane<lanes;++lane){
    const uint64_t token=submitted++;
    network.schedule_ns(10,[&,group,s,d,src,dst,token,lane,pending,bytes](){
     log("astra_submit",token,src,dst,bytes);
     network.submit(token,src,dst,bytes,[&,group,s,src,dst,token,pending,bytes](){
      ++acked; log("astra_send_complete",token,src,dst,bytes);
      if(--pending->tx==0)schedules[group]->sent(s);
     },[&,group,d,src,dst,token,pending,bytes](){
      ++delivered; log("astra_host_complete",token,src,dst,bytes);
      if(--pending->rx==0)schedules[group]->received(d);
     },groups==1?64*src+dst:pair_key(src,dst,lane));
    });
   }
  }));
 }
 for(auto& schedule:schedules)schedule->start();
 network.run();
 const bool valid=network.valid() && submitted==groups*ranks*(ranks-1)*lanes &&
                  submitted==acked && submitted==delivered;
 std::cout<<"{\"event\":\"direct_result\",\"valid\":"<<(valid?"true":"false")<<",\"messages\":"<<submitted<<"}\n";
 return valid?0:1;
}

int incast_victim(astra_rdma::Backend& network) {
 int acked=0,received=0;
 for(const auto& qp:study::incast_qps()){
  auto submit=[&,qp](){
   const auto start=network.now_ps();
   network.submit(qp.id,qp.src,qp.dst,qp.bytes,[&](){++acked;},[&,qp,start](){
    ++received;
    std::cout<<std::fixed<<std::setprecision(6)<<"{\"event\":\"incast_qp_complete\",\"qp\":"<<qp.id
             <<",\"src_nic\":"<<qp.src<<",\"dst_nic\":"<<qp.dst<<",\"start_us\":"<<start/1e6
             <<",\"time_us\":"<<network.now_ps()/1e6<<"}\n";
   },qp.key);
  };
  if(qp.start_ns)network.schedule_ns(qp.start_ns,submit);
  else submit();
 }
 network.run();
 const bool valid=network.valid() && acked==21 && received==21;
 std::cout<<"{\"event\":\"direct_result\",\"valid\":"<<(valid?"true":"false")<<",\"messages\":"<<received<<"}\n";
 return valid?0:1;
}

int main(int argc,char** argv) {
 if(argc<5 || argc>7){
  std::cerr<<"Usage: simulate {strict8|single10|moe64|incast-victim|linear-sync8|linear-sync16|linear-sync8-2qp} "
           <<"{off|tail|tx-margin|ingress|ingress-xon|beta-continuous|beta-discrete|smart|fixed} "
           <<"{50|100|200} {41|42} [mprdma_cc|nscc|dcqcn] [ops|ecmp|fixed]\n";
  return 2;
 }
 try {
  const std::string schedule=argv[1],requested=argv[2],rate=argv[3],seed=argv[4];
  const std::string policy=requested=="smart"?"pause-alpha":requested=="fixed"?"fixed-1over128":requested;
  if(schedule!="moe64" && schedule!="incast-victim" && schedule!="strict8" && schedule!="single10" && schedule!="linear-sync8" && schedule!="linear-sync16" && schedule!="linear-sync8-2qp")
   throw std::invalid_argument("unknown schedule: "+schedule);
  if(rate!="50" && rate!="100" && rate!="200")throw std::invalid_argument("invalid NIC rate: "+rate);
  if(seed!="41" && seed!="42")throw std::invalid_argument("invalid seed: "+seed);
  if(policy!="tail" && policy!="off" && policy!="tx-margin" && policy!="ingress" && policy!="ingress-xon" &&
     policy!="beta-continuous" && policy!="beta-discrete" && policy!="pause-alpha" && policy!="fixed-1over128")throw std::invalid_argument("unknown study policy: "+policy);
  astra_rdma::BackendConfig config;
  config.cc=argc>=6?argv[5]:"mprdma_cc";
  if(schedule=="moe64" && config.cc=="dcqcn") config.dcqcn_initial_gbps=20;
  const bool primary=schedule=="strict8" || schedule=="single10" || schedule=="moe64" || schedule=="incast-victim";
  config.lb=(schedule=="single10" || schedule=="incast-victim") && argc<7?"fixed":argc==7?argv[6]:(!primary && config.cc=="dcqcn"?"ecmp":"ops");
  config.nscc_one_bdp=primary || schedule=="linear-sync8";
  config.trim_policy=policy;
  config.trim_execution="polled";
  config.trim_poll_us=1;
  config.trim_read_delay_us=1;
  config.trim_margin_bytes=192*1024;
  config.seed=std::stoi(seed);
  config.observe_nic=config.fault_nic=56;
  config.observe_until_us=5000;
  config.consume_gbps=std::stoi(rate);
  config.fault_duration_us=schedule=="incast-victim"?200:config.max_time_us-config.fault_start_us-1;
  astra_rdma::Backend network(config);
  if(schedule=="incast-victim")return incast_victim(network);
  if(schedule=="single10"){
   int sent=0,received=0;
   for(int id=0;id<10;++id){
    network.submit(id,0,56,3U<<20,[&](){++sent;},[&,id](){
     ++received;
     std::cout<<std::fixed<<std::setprecision(6)<<"{\"event\":\"single10_complete\",\"qp\":"<<id
              <<",\"fct_us\":"<<network.now_ps()/1e6<<"}\n";
    },id);
   }
   network.run();
   bool valid=network.valid() && sent==10 && received==10;
   std::cout<<"{\"event\":\"direct_result\",\"valid\":"<<(valid?"true":"false")<<",\"messages\":"<<received<<"}\n";
   return valid?0:1;
  }
  if(schedule=="strict8" || schedule=="moe64"){
   using astra_rdma::DirectSchedule;
   const int groups=schedule=="moe64"?1:2;
   return simulate<DirectSchedule>(network,1,[groups](auto launch){return std::make_unique<DirectSchedule>(64/groups,8,true,launch);},groups);
  }
  const int lanes=schedule=="linear-sync8-2qp"?2:1;
  const int window=schedule=="linear-sync16"?16:8;
  return simulate<LinearSchedule>(network,lanes,[window](auto launch){
   return std::make_unique<LinearSchedule>(32,window,launch);
  });
 } catch(const std::exception& e){
  std::cerr<<e.what()<<"\n";return 2;
 }
}
