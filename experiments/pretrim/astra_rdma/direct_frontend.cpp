#include "backend.h"
#include "direct_schedule.h"
#include <iostream>
#include <iomanip>
#include <map>
#include <set>
// Standalone synthetic global A2A input, no Chakra/ASTRA dependency at runtime.
int main(int argc,char**argv){try{
 std::map<std::string,std::string> o;
 const std::set<std::string> known={"--ranks","--pair-bytes","--message-scheduling","--trim-policy","--trim-threshold","--trim-ingress-rho","--trim-execution-model","--trim-ingress-margin-kib","--trim-pfc-poll-us","--trim-pfc-read-delay-us","--fault-nic","--consume-gbps","--fault-start-us","--fault-duration-us","--observe-nic","--observe-until-us","--cc","--lb"};
 for(int i=1;i<argc;i+=2){
  std::string option=argv[i];
  if(!known.count(option))throw std::invalid_argument("unknown option "+option);
  if(i+1==argc)throw std::invalid_argument("missing value for "+option);
  o[option]=argv[i+1];
 }
 auto get=[&](const std::string& k,const std::string& d){return o.count(k)?o.at(k):d;};
 int ranks=std::stoi(get("--ranks","64"));if(ranks<2||ranks>64)throw std::invalid_argument("ranks");
 uint64_t bytes=std::stoull(get("--pair-bytes","1048576"));
 std::string mode=get("--message-scheduling","native");if(mode!="native"&&mode!="strict8")throw std::invalid_argument("scheduling");
 astra_rdma::BackendConfig c;c.lb=get("--lb","ops");c.cc=get("--cc","auto");c.trim_policy=get("--trim-policy","off");
 c.trim_execution=get("--trim-execution-model","ideal");c.trim_rho=std::stod(get("--trim-ingress-rho","0.125"));
 c.trim_threshold_bytes=std::stoull(get("--trim-threshold","100"))*1024;
 if(o.count("--trim-ingress-margin-kib"))c.trim_margin_bytes=std::stoull(o.at("--trim-ingress-margin-kib"))*1024;
 c.trim_poll_us=std::stod(get("--trim-pfc-poll-us","2"));c.trim_read_delay_us=std::stod(get("--trim-pfc-read-delay-us","1"));
 c.fault_nic=std::stoi(get("--fault-nic","-1"));c.consume_gbps=std::stod(get("--consume-gbps","200"));
 c.fault_start_us=std::stoull(get("--fault-start-us","50"));c.fault_duration_us=std::stoull(get("--fault-duration-us","1000"));
 c.observe_nic=std::stoi(get("--observe-nic","56"));c.observe_until_us=std::stoull(get("--observe-until-us","3000"));
 astra_rdma::Backend b(c);uint64_t id=0,tx=0,rx=0;double last=0;
 std::cout<<"{\"event\":\"direct_run_config\",\"ranks\":"<<ranks<<",\"pair_bytes\":"<<bytes
  <<",\"message_scheduling\":\""<<mode<<"\",\"trim_policy\":\""<<c.trim_policy
  <<"\",\"trim_execution\":\""<<c.trim_execution<<"\",\"trim_rho\":"<<c.trim_rho
  <<",\"trim_threshold_bytes\":"<<c.trim_threshold_bytes<<",\"trim_margin_bytes\":"<<c.effective_trim_margin_bytes()
  <<",\"trim_poll_us\":"<<c.trim_poll_us<<",\"trim_read_delay_us\":"<<c.trim_read_delay_us
  <<",\"fault_nic\":"<<c.fault_nic<<",\"consume_gbps\":"<<c.consume_gbps
  <<",\"fault_start_us\":"<<c.fault_start_us<<",\"fault_duration_us\":"<<c.fault_duration_us<<"}\n";
 astra_rdma::DirectSchedule* scheduler=nullptr;
 auto log=[&](const char* e,uint64_t token,int s,int d){std::cout<<std::fixed<<std::setprecision(6)<<"{\"event\":\""<<e<<"\",\"time_us\":"<<b.now_ps()/1e6<<",\"message\":"<<token<<",\"src_rank\":"<<s<<",\"dst_rank\":"<<d<<",\"src_nic\":"<<s<<",\"dst_nic\":"<<d<<",\"bytes\":"<<bytes<<"}\n";};
 astra_rdma::DirectSchedule schedule(ranks,8,mode=="strict8",[&](int s,int d){
  uint64_t token=id++;
  b.schedule_ns(10,[&,s,d,token](){log("astra_submit",token,s,d);
   b.submit(token,s,d,bytes,[&,s,d,token](){++tx;log("astra_send_complete",token,s,d);scheduler->sent(s);},
    [&,s,d,token](){++rx;last=b.now_ps()/1e6;log("astra_host_complete",token,s,d);scheduler->received(d);});
  });
 });scheduler=&schedule;schedule.start();b.run();
 bool valid=b.valid()&&tx==uint64_t(ranks*(ranks-1))&&rx==tx;
 std::cout<<"{\"event\":\"direct_result\",\"valid\":"<<(valid?"true":"false")<<",\"messages\":"<<id<<",\"last_host_us\":"<<last<<",\"scheduling\":\""<<mode<<"\"}\n";
 return valid?0:1;
}catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 2;}}
