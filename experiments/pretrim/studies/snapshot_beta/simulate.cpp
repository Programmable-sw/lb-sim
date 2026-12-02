#include "backend.h"
#include "direct_schedule.h"
#include "linear_schedule.h"
#include "pair_keys.h"
#include <iomanip>
#include <iostream>
#include <memory>
#include <vector>

template<class Schedule,class MakeSchedule>
int simulate(astra_rdma::Backend& network,int lanes,MakeSchedule make_schedule) {
 constexpr int groups=2, ranks=32;
 const uint64_t bytes=(1U<<20)/lanes;
 uint64_t submitted=0,acked=0,delivered=0;
 std::vector<std::unique_ptr<Schedule>> schedules;
 auto log=[&](const char* event,uint64_t token,int src,int dst){
  std::cout<<std::fixed<<std::setprecision(6)<<"{\"event\":\""<<event<<"\",\"time_us\":"<<network.now_ps()/1e6
           <<",\"message\":"<<token<<",\"src_nic\":"<<src<<",\"dst_nic\":"<<dst<<",\"bytes\":"<<bytes<<"}\n";
 };
 for(int group=0;group<groups;++group){
  schedules.push_back(make_schedule([&,group](int s,int d){
   const int src=group+s*groups,dst=group+d*groups;
   struct Pending {int tx,rx;};
   auto pending=std::make_shared<Pending>(Pending{lanes,lanes});
   for(int lane=0;lane<lanes;++lane){
    const uint64_t token=submitted++;
    network.schedule_ns(10,[&,group,s,d,src,dst,token,lane,pending](){
     log("astra_submit",token,src,dst);
     network.submit(token,src,dst,bytes,[&,group,s,src,dst,token,pending](){
      ++acked; log("astra_send_complete",token,src,dst);
      if(--pending->tx==0)schedules[group]->sent(s);
     },[&,group,d,src,dst,token,pending](){
      ++delivered; log("astra_host_complete",token,src,dst);
      if(--pending->rx==0)schedules[group]->received(d);
     },pair_key(src,dst,lane));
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

int main(int argc,char** argv) {
 if(argc!=5){
  std::cerr<<"Usage: simulate {strict8|linear-sync16|linear-sync8-2qp} "
           <<"{off|tx-margin|ingress|ingress-xon|beta-continuous|beta-discrete} "
           <<"{50|100|200} {41|42}\n";
  return 2;
 }
 try {
  const std::string schedule=argv[1],policy=argv[2],rate=argv[3],seed=argv[4];
  if(schedule!="strict8" && schedule!="linear-sync16" && schedule!="linear-sync8-2qp")
   throw std::invalid_argument("unknown schedule: "+schedule);
  if(rate!="50" && rate!="100" && rate!="200")throw std::invalid_argument("invalid NIC rate: "+rate);
  if(seed!="41" && seed!="42")throw std::invalid_argument("invalid seed: "+seed);
  if(policy!="off" && policy!="tx-margin" && policy!="ingress" && policy!="ingress-xon" &&
     policy!="beta-continuous" && policy!="beta-discrete")throw std::invalid_argument("unknown study policy: "+policy);
  astra_rdma::BackendConfig config;
  config.lb="ops";
  config.trim_policy=policy;
  config.trim_execution="polled";
  config.trim_poll_us=1;
  config.trim_read_delay_us=1;
  config.trim_margin_bytes=192*1024;
  config.seed=std::stoi(seed);
  config.observe_nic=config.fault_nic=56;
  config.observe_until_us=5000;
  config.consume_gbps=std::stoi(rate);
  config.fault_duration_us=config.max_time_us-config.fault_start_us-1;
  astra_rdma::Backend network(config);
  if(schedule=="strict8"){
   using astra_rdma::DirectSchedule;
   return simulate<DirectSchedule>(network,1,[](auto launch){return std::make_unique<DirectSchedule>(32,8,true,launch);});
  }
  const int lanes=schedule=="linear-sync16"?1:2;
  return simulate<LinearSchedule>(network,lanes,[lanes](auto launch){
   return std::make_unique<LinearSchedule>(32,16/lanes,launch);
  });
 } catch(const std::exception& e){
  std::cerr<<e.what()<<"\n";return 2;
 }
}
