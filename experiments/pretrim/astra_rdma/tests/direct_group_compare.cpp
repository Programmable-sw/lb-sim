// Diagnostic harness: existing receive-driven DirectSchedule, no ASTRA runtime.
#include "backend.h"
#include "direct_schedule.h"
#include <cassert>
#include <iomanip>
#include <iostream>
#include <memory>
#include <vector>
int main(int argc,char**argv){
 assert(argc==3||argc==4);int groups=std::stoi(argv[1]);assert(groups==1||groups==2);
 bool strict=argc==4; if(strict)assert(std::string(argv[3])=="strict8");
 astra_rdma::BackendConfig c;c.lb="ops";c.fault_nic=56;c.consume_gbps=200;
 c.trim_policy=argv[2];c.trim_margin_bytes=192*1024;c.observe_nic=56;c.observe_until_us=5000;
 astra_rdma::Backend b(c);uint64_t id=0,tx=0,rx=0;constexpr uint64_t bytes=1048576;
 std::vector<std::unique_ptr<astra_rdma::DirectSchedule>> schedules;
 auto log=[&](const char* e,uint64_t token,int s,int d){
  std::cout<<std::fixed<<std::setprecision(6)<<"{\"event\":\""<<e<<"\",\"time_us\":"<<b.now_ps()/1e6
   <<",\"message\":"<<token<<",\"src_rank\":"<<s<<",\"dst_rank\":"<<d
   <<",\"src_nic\":"<<s<<",\"dst_nic\":"<<d<<",\"bytes\":"<<bytes<<"}\n";
 };
 for(int g=0;g<groups;++g){
  schedules.emplace_back(new astra_rdma::DirectSchedule(64/groups,8,strict,[&,g](int s,int d){
   int src=g+s*groups,dst=g+d*groups;uint64_t token=id++;
   b.schedule_ns(10,[&,g,s,d,src,dst,token](){
    log("astra_submit",token,src,dst);
    b.submit(token,src,dst,bytes,[&,g,s,src,dst,token](){++tx;log("astra_send_complete",token,src,dst);schedules[g]->sent(s);},
     [&,g,d,src,dst,token](){++rx;log("astra_host_complete",token,src,dst);schedules[g]->received(d);});
   });
  }));
 }
 for(auto& s:schedules)s->start();b.run();
 bool valid=b.valid()&&id==64*(64/groups-1)&&id==tx&&id==rx;
 std::cout<<"{\"event\":\"direct_result\",\"valid\":"<<(valid?"true":"false")<<",\"messages\":"<<id<<"}\n";
 return valid?0:1;
}
