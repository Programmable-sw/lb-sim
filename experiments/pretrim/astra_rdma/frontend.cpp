#include "backend.h"
#include "message_matcher.h"
#include "message_window.h"
#include "astra-sim/common/AstraNetworkAPI.hh"
#include "astra-sim/common/Logging.hh"
#include "astra-sim/system/Sys.hh"
#include "astra-sim/workload/Workload.hh"
#include "extern/remote_memory_backend/analytical/AnalyticalRemoteMemory.hh"
#include <algorithm>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <vector>
using namespace AstraSim;
namespace {
struct Session {
 astra_rdma::Backend backend;
 astra_rdma::MessageMatcher matcher;
 astra_rdma::MessageWindow window;
 std::vector<int> nics;
 std::set<int> finished;
 uint64_t submitted_bytes=0,tx_callbacks=0,rx_callbacks=0;
 Session(const astra_rdma::BackendConfig& c,std::vector<int> map,size_t cap):backend(c),matcher(c.max_messages),window(cap),nics(std::move(map)){}
 void log(const std::string& event,uint64_t id,int src,int dst,uint64_t bytes){
  std::cout<<std::fixed<<std::setprecision(6)<<"{\"event\":\""<<event<<"\",\"time_us\":"<<backend.now_ps()/1e6
   <<",\"message\":"<<id<<",\"src_rank\":"<<src<<",\"dst_rank\":"<<dst
   <<",\"src_nic\":"<<nics.at(src)<<",\"dst_nic\":"<<nics.at(dst)<<",\"bytes\":"<<bytes<<"}\n";
 }
};
class Api final:public AstraNetworkAPI {
 Session& s;
public:
 Api(int rank,Session& session):AstraNetworkAPI(rank),s(session){}
 timespec_t sim_get_time()override{return {NS,s.backend.now_ps()/1000.0};}
 void sim_schedule(timespec_t delta,void(*fn)(void*),void* arg)override{
  if(delta.time_res!=NS||!fn)throw std::runtime_error("ASTRA API expects nanosecond callbacks");
  s.backend.schedule_ns(delta.time_val,[fn,arg](){fn(arg);});
 }
 double get_BW_at_dimension(int dim)override{
  if(dim!=0)throw std::runtime_error("adapter supports one logical dimension");
  return 50; // GB/s = bytes/ns, 400Gbps. Not the RDMA physical service model.
 }
 int sim_send(void*,uint64_t bytes,int,int dst,int tag,sim_request*,void(*fn)(void*),void* arg)override{
  const int src=rank;s.nics.at(src);s.nics.at(dst);
  auto id=s.matcher.send(src,dst,tag,bytes,[this,fn,arg](){
   ++s.tx_callbacks;s.backend.schedule_ns(0,[fn,arg](){fn(arg);});
  });
  s.submitted_bytes+=bytes;s.log("astra_request",id,src,dst,bytes);
  s.window.submit(id,s.nics[src],[this,id,src,dst,bytes](){
   s.log("astra_submit",id,src,dst,bytes);
   s.backend.submit(id,s.nics[src],s.nics[dst],bytes,
   [this,id,src,dst,bytes](){s.log("astra_send_complete",id,src,dst,bytes);s.matcher.sent(id);s.window.complete(id);},
   [this,id,src,dst,bytes](){s.log("astra_host_complete",id,src,dst,bytes);s.matcher.received(id);});
  });
  return 0;
 }
 int sim_recv(void*,uint64_t bytes,int,int src,int tag,sim_request*,void(*fn)(void*),void* arg)override{
  s.nics.at(src);s.nics.at(rank);
  s.matcher.recv(src,rank,tag,bytes,[this,fn,arg](){
   ++s.rx_callbacks;s.backend.schedule_ns(0,[fn,arg](){fn(arg);});
  });return 0;
 }
 void sim_notify_finished()override{
  if(!s.finished.insert(rank).second)throw std::runtime_error("rank completed twice");
  std::cout<<"{\"event\":\"astra_rank_complete\",\"rank\":"<<rank
   <<",\"time_us\":"<<s.backend.now_ps()/1e6<<"}\n";
  // Do not truncate real queued frames/ACKs when the workload finishes.
 }
};
}
int main(int argc,char**argv){
 try {
  std::map<std::string,std::string> opts;
  for(int i=1;i<argc;i+=2){if(i+1==argc)throw std::runtime_error("missing value for "+std::string(argv[i]));opts[argv[i]]=argv[i+1];}
  const std::set<std::string> known={"--ranks","--rank-map","--workload","--system","--memory","--cc","--lb","--max-messages","--end-us","--comm-groups","--fault-nic","--consume-gbps","--fault-start-us","--fault-duration-us","--observe-nic","--observe-until-us"};
  const std::set<std::string> trim_opts={"--trim-policy","--trim-threshold","--trim-ingress-rho","--trim-ingress-margin-kib","--trim-execution-model","--trim-pfc-poll-us","--trim-pfc-read-delay-us","--trim-gated-ecn","--trim-nack-ecn-only","--trace-message"};
  for(auto& kv:opts)if(!known.count(kv.first)&&!trim_opts.count(kv.first)&&kv.first!="--message-scheduling")throw std::runtime_error("unknown option "+kv.first);
  astra_rdma::BackendConfig c;
  if(opts.count("--trace-message"))c.trace_message=std::stoll(opts.at("--trace-message"));
  if(opts.count("--trim-nack-ecn-only")){
   auto v=opts.at("--trim-nack-ecn-only");if(v!="on"&&v!="off")throw std::runtime_error("trim-nack-ecn-only must be on/off");
   c.trim_nack_ecn_only=v=="on";
  }
  if(opts.count("--trim-gated-ecn")){
   auto v=opts.at("--trim-gated-ecn");if(v!="on"&&v!="off")throw std::runtime_error("trim-gated-ecn must be on/off");
   c.trim_gated_ecn=v=="on";
  }
  if(opts.count("--trim-policy"))c.trim_policy=opts.at("--trim-policy");
  if(opts.count("--trim-threshold"))c.trim_threshold_bytes=std::stoull(opts.at("--trim-threshold"))*1024;
  if(opts.count("--trim-ingress-rho"))c.trim_rho=std::stod(opts.at("--trim-ingress-rho"));
  if(opts.count("--trim-ingress-margin-kib"))c.trim_margin_bytes=std::stoull(opts.at("--trim-ingress-margin-kib"))*1024;
  if(opts.count("--trim-execution-model"))c.trim_execution=opts.at("--trim-execution-model");
  if(opts.count("--trim-pfc-poll-us"))c.trim_poll_us=std::stod(opts.at("--trim-pfc-poll-us"));
  if(opts.count("--trim-pfc-read-delay-us"))c.trim_read_delay_us=std::stod(opts.at("--trim-pfc-read-delay-us"));
  c.validate_trim();
  if(!opts.count("--ranks"))throw std::runtime_error("missing required --ranks");
  int ranks=std::stoi(opts.at("--ranks"));if(ranks<2||ranks>64)throw std::runtime_error("ranks must be 2..64");
  std::vector<int> map;
  if(opts.count("--rank-map")){std::stringstream ss(opts.at("--rank-map"));std::string x;while(std::getline(ss,x,','))map.push_back(std::stoi(x));}
  else for(int i=0;i<ranks;++i)map.push_back(i);
  if(map.size()!=size_t(ranks)||std::set<int>(map.begin(),map.end()).size()!=size_t(ranks)||*std::min_element(map.begin(),map.end())<0||*std::max_element(map.begin(),map.end())>=64)throw std::runtime_error("invalid rank-to-NIC mapping");
  if(opts.count("--fault-nic"))c.fault_nic=std::stoi(opts.at("--fault-nic"));
  if(opts.count("--consume-gbps"))c.consume_gbps=std::stod(opts.at("--consume-gbps"));
  if(opts.count("--fault-start-us"))c.fault_start_us=std::stoull(opts.at("--fault-start-us"));
  if(opts.count("--fault-duration-us"))c.fault_duration_us=std::stoull(opts.at("--fault-duration-us"));
  if(opts.count("--observe-nic"))c.observe_nic=std::stoi(opts.at("--observe-nic"));
  if(opts.count("--observe-until-us"))c.observe_until_us=std::stoull(opts.at("--observe-until-us"));
  if(opts.count("--cc"))c.cc=opts.at("--cc");
  if(opts.count("--lb"))c.lb=opts.at("--lb");
  if(opts.count("--max-messages"))c.max_messages=std::stoull(opts.at("--max-messages"));
  if(c.max_messages==0||c.max_messages>8192)throw std::runtime_error("max-messages must be 1..8192");
  if(opts.count("--end-us"))c.max_time_us=std::stoull(opts.at("--end-us"));
  if(!c.max_time_us||c.max_time_us>250000)throw std::runtime_error("end-us out of range");
  LoggerFactory::init("empty");
  // ASTRA's asynchronous console sink can interleave inside simulator JSON.
  // Keep its file sinks; disable only the shared console sink before any Sys.
  for(auto& sink:LoggerFactory::get_logger("rdma_adapter")->sinks())
   if(std::dynamic_pointer_cast<spdlog::sinks::stdout_color_sink_mt>(sink))sink->set_level(spdlog::level::off);
  std::string scheduling=opts.count("--message-scheduling")?opts.at("--message-scheduling"):"native";
  if(scheduling!="native"&&scheduling!="strict8")throw std::runtime_error("message-scheduling must be native or strict8");
  Session s(c,map,scheduling=="strict8"?8:0);
  std::cout<<"{\"event\":\"astra_run_config\",\"fault_nic\":"<<c.fault_nic
   <<",\"consume_gbps\":"<<c.consume_gbps<<",\"fault_start_us\":"<<c.fault_start_us
   <<",\"fault_duration_us\":"<<c.fault_duration_us<<",\"observe_nic\":"<<c.observe_nic
   <<",\"queue_sample_until_us\":"<<c.observe_until_us
   <<",\"actual_cc\":\""<<c.effective_cc()<<"\",\"fabric_pfc\":true,\"trim\":"<<(c.trim_policy!="off"?"true":"false")
   <<",\"trim_policy\":\""<<c.trim_policy<<"\",\"trim_execution\":\""<<c.trim_execution
   <<"\",\"trim_rho\":"<<c.trim_rho<<",\"trim_threshold_bytes\":"<<c.trim_threshold_bytes
   <<",\"trim_margin_bytes\":"<<c.effective_trim_margin_bytes()<<",\"trim_poll_us\":"<<c.trim_poll_us
   <<",\"trim_read_delay_us\":"<<c.trim_read_delay_us<<",\"message_scheduling\":\""<<scheduling<<"\"}\n";
  Analytical::AnalyticalRemoteMemory memory(opts.at("--memory"));
  std::vector<std::unique_ptr<Api>> apis;
  std::vector<Sys*> systems; // ASTRA retains cross-rank pointers for process lifetime.
  std::vector<int> dims{ranks},queues{1};
  for(int i=0;i<ranks;++i){
   apis.emplace_back(new Api(i,s));
   systems.push_back(new Sys(i,opts.at("--workload"),opts.count("--comm-groups")?opts.at("--comm-groups"):"empty",opts.at("--system"),&memory,apis.back().get(),dims,queues,1.0,1.0,false));
  }
  for(auto* sys:systems)sys->workload->fire();
  s.backend.run();
  bool valid=s.backend.valid()&&s.window.empty()&&s.finished.size()==size_t(ranks)&&s.matcher.pending()==0&&
   s.tx_callbacks==s.matcher.sends()&&s.rx_callbacks==s.matcher.sends();
  std::cout<<"{\"event\":\"astra_result\",\"valid\":"<<(valid?"true":"false")
   <<",\"ranks_completed\":"<<s.finished.size()<<",\"messages\":"<<s.matcher.sends()
   <<",\"payload_bytes\":"<<s.submitted_bytes<<",\"send_callbacks\":"<<s.tx_callbacks
   <<",\"recv_callbacks\":"<<s.rx_callbacks<<",\"unmatched_messages\":"<<s.matcher.pending()<<"}\n";
  LoggerFactory::shutdown();return valid?0:1;
 }catch(const std::exception&e){std::cerr<<"ASTRA-RDMA failure: "<<e.what()<<"\n";return 2;}
}
