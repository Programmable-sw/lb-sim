// Same RDMA backend as linear-sync; sliding TX window independent of local RX.
#include "backend.h"
#include "direct_schedule.h"
#include <cassert>
#include <iomanip>
#include <iostream>
#include <memory>
#include <vector>
int main(int argc,char**argv){
 assert(argc==4);int groups=std::stoi(argv[1]);assert(groups==1||groups==2);
 assert(groups == 2 && std::string(argv[3]) == "sendonly");
 astra_rdma::BackendConfig c;c.lb="ops";c.fault_nic=56;c.consume_gbps=200;
 c.trim_policy=argv[2];c.trim_execution="polled";c.seed=std::stoi(std::getenv("EXP_SEED"));
 c.trim_poll_us=std::stod(std::getenv("POLL_US"));c.trim_read_delay_us=1;
 // 400G = 50,000 bytes/us. 16 independent ingress links and Leaf alpha = 1/32.
 const uint64_t per_link=50000*(c.trim_poll_us+c.trim_read_delay_us)+4150;
 c.trim_margin_bytes=std::stoull(std::getenv("STRICT8_MARGIN_BYTES"));std::cerr<<"trim_margin_bytes="<<c.trim_margin_bytes<<"\n";c.observe_nic=56;c.observe_until_us=5000;
 c.consume_gbps=std::stoi(std::getenv("NIC_RATE"));c.fault_duration_us=c.max_time_us-c.fault_start_us-1;astra_rdma::Backend b(c);uint64_t id=0,tx=0,rx=0;constexpr uint64_t bytes=1048576;
 std::vector<std::unique_ptr<astra_rdma::DirectSchedule>> schedules;
 auto log=[&](const char* e,uint64_t token,int s,int d){
  std::cout<<std::fixed<<std::setprecision(6)<<"{\"event\":\""<<e<<"\",\"time_us\":"<<b.now_ps()/1e6
   <<",\"message\":"<<token<<",\"src_rank\":"<<s<<",\"dst_rank\":"<<d
   <<",\"src_nic\":"<<s<<",\"dst_nic\":"<<d<<",\"bytes\":"<<bytes<<"}\n";
 };
 for(int g=0;g<groups;++g){
  schedules.emplace_back(new astra_rdma::DirectSchedule(64/groups,8,true,[&,g](int s,int d){
   int src=g+s*groups,dst=g+d*groups;uint64_t token=id++;
   b.schedule_ns(10,[&,g,s,d,src,dst,token](){
    log("astra_submit",token,src,dst);
    b.submit(token,src,dst,bytes,[&,g,s,src,dst,token](){++tx;log("astra_send_complete",token,src,dst);schedules[g]->sent(s);},
     [&,g,d,src,dst,token](){++rx;log("astra_host_complete",token,src,dst);});
   });
  }));
 }
 for(auto& s:schedules)s->start();b.run();
 bool valid=b.valid()&&id==64*(64/groups-1)&&id==tx&&id==rx;
 std::cout<<"{\"event\":\"direct_result\",\"valid\":"<<(valid?"true":"false")<<",\"messages\":"<<id<<"}\n";
 return valid?0:1;
}
