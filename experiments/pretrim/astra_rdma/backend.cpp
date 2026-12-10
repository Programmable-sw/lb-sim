#include "backend.h"
#include <cmath>
#include <limits>
#include <stdexcept>
// Snapshot preparation removes only the standalone CLI entry.
#include "model/main.cpp"
namespace astra_rdma {
struct Backend::Impl {
 EventList& events;
 Experiment model;
 uint64_t submitted_bytes=0,payload_limit;
 Impl(const BackendConfig& c):events(EventList::getTheEventList()),
   model(events,"ASTRA",c.seed,"astra_dynamic","dctcp","off"),payload_limit(c.max_payload_bytes) {
  if(c.seed!=41 && c.seed!=42)throw std::runtime_error("supported experiment seeds are 41 and 42");
  const auto selected=c.effective_cc();
  unordered_enabled=true;artifact_lb_enabled=true;independent_window_cc=selected!="dcqcn";
  if(selected=="dcqcn"){
   dcqcn_model="nvidia-barre";dcqcn_mlx_config=pretrim::DcqcnMlxConfig::selected_default();
   if(c.dcqcn_initial_gbps)dcqcn_mlx_config.initial_gbps=*c.dcqcn_initial_gbps;
   dcqcn_pacing="qp";dcqcn_feedback="cnp";
  }
  if((selected=="dcqcn" && c.lb!="ecmp" && c.lb!="ops" && c.lb!="fixed") ||
     (selected!="dcqcn" && (c.lb=="ecmp" || (selected!="mprdma_cc" && selected!="nscc"))))
   throw std::invalid_argument("DCQCN supports ECMP and OPS; window CC supports packet routing");
  artifact_cc_name=selected;
  reps_mprdma_window_profile=selected=="mprdma_cc";reps_window_iw_bdp=reps_mprdma_window_profile || (selected=="nscc" && c.nscc_one_bdp);
  diagnostic_sender_window_psn=0;light_summary=true;
  if(c.diagnostic_impairment!="none"&&c.diagnostic_impairment!="payload-loss"&&c.diagnostic_impairment!="late-first")throw std::runtime_error("unsupported test impairment");
  unordered_test_fault=c.diagnostic_impairment;
  if(c.lb!="fixed"&&c.lb!="ops"&&c.lb!="ecmp"&&c.lb!="reps"&&c.lb!="mprdma")throw std::runtime_error("unsupported LB");
  c.validate_trim();
  trim_gated_ecn=c.trim_gated_ecn;
  trim_nack_ecn_only=c.trim_nack_ecn_only;
  trim_execution_model=c.trim_execution;trim_execution_explicit=true;
  trim_new_policy_explicit=true;trim_adaptive_gamma=0;
  trim_threshold_policy=c.trim_policy=="tail"?pretrim::TrimThresholdPolicy::Tail:
    c.trim_policy=="rho"?pretrim::TrimThresholdPolicy::Rho:
    c.trim_policy=="tx-margin"?pretrim::TrimThresholdPolicy::TxMargin:
    c.trim_policy=="ingress-xon"?pretrim::TrimThresholdPolicy::IngressXon:
    c.trim_policy=="beta-continuous"?pretrim::TrimThresholdPolicy::ContinuousBeta:
    c.trim_policy=="beta-discrete"?pretrim::TrimThresholdPolicy::DiscreteBeta:
    c.trim_policy=="fixed-1over128"?pretrim::TrimThresholdPolicy::FixedAlpha128:
    c.trim_policy=="pause-alpha"?pretrim::TrimThresholdPolicy::PauseAlpha:
    c.trim_policy=="ingress"?pretrim::TrimThresholdPolicy::Ingress:pretrim::TrimThresholdPolicy::Fixed;
  trim_ingress_rho_ppm=static_cast<uint32_t>(std::llround(c.trim_rho*1000000));
  trim_ingress_margin_bytes=c.effective_trim_margin_bytes();
  trim_pfc_poll_us=c.trim_poll_us;trim_pfc_read_delay_us=c.trim_read_delay_us;
  model.configure(c.trim_policy!="off" && c.trim_policy!="tail","normal");model.set_lb(c.lb);model.set_protocol(c.lb=="fixed"||c.lb=="ops"||c.lb=="ecmp"?"dcqcn":c.lb);
  model.set_feedback_contract("finite_rx_selective_v1","missing_ce_path_v1");
  model.set_rx_window(16384);model.set_rx_metadata_scope(true);
  model.set_experiment_params(200,c.trim_threshold_bytes,20*1024*1024,20*1024*1024);
  const uint64_t packets=pretrim::network_bdp_wire_packets(WIRE);
  const uint64_t lo=((packets+4)/5)*WIRE,hi=((4*packets+4)/5)*WIRE;
  model.set_ecn(lo,hi,lo,hi,1.0,c.seed);model.set_host_consume(400,true);
  model.set_metrics_only(true);
  wiring_end_us=c.max_time_us;EventList::setEndtime(c.max_time_us*1000000ULL);
  model.astra_initialize(c.max_messages);
  model.astra_set_trace_message(c.trace_message);
  if(c.fault_nic < -1 || c.fault_nic>=64 || c.observe_nic < -1 || c.observe_nic>=64 ||
     !std::isfinite(c.consume_gbps)||c.consume_gbps<0||c.consume_gbps>400||
     (c.fault_nic>=0&&(!c.fault_duration_us||c.fault_start_us>=c.max_time_us||
       c.fault_duration_us>=c.max_time_us-c.fault_start_us))||
     (c.observe_nic>=0&&c.observe_until_us>=c.max_time_us))
   throw std::runtime_error("invalid NIC degradation configuration");
  model.astra_diagnostics(c.observe_nic,c.observe_until_us);
  if(c.fault_nic>=0)model.astra_degrade(c.fault_nic,c.consume_gbps,c.fault_start_us,c.fault_duration_us);
 }
};
Backend::Backend(const BackendConfig& c):impl_(new Impl(c)){}
Backend::~Backend()=default;
uint64_t Backend::now_ps()const{return impl_->events.now();}
void Backend::schedule_ns(double delta,std::function<void()> fn){
 if(!std::isfinite(delta)||delta<0||delta>1e12)throw std::runtime_error("invalid ASTRA relative time");
 // Round up to the simulator picosecond resolution; never schedule into the past.
 impl_->model.astra_schedule(now_ps()+static_cast<uint64_t>(std::ceil(delta*1000)),std::move(fn));
}
void Backend::submit(uint64_t id,int src,int dst,uint64_t bytes,std::function<void()> tx,std::function<void()> rx,int ops_key){
 if(src<0||src>=64||dst<0||dst>=64)throw std::runtime_error("invalid NIC id");
 if(bytes>impl_->payload_limit-impl_->submitted_bytes)throw std::runtime_error("RDMA run payload budget exceeded");
 impl_->submitted_bytes+=bytes;
 if(bytes==0||src==dst){schedule_ns(0,std::move(tx));schedule_ns(0,std::move(rx));return;}
 impl_->model.astra_submit(id,src,dst,bytes,std::move(tx),std::move(rx),ops_key);
}
void Backend::run(){impl_->model.astra_run();
 std::cout<<"{\"event\":\"trim_nack_summary\",\"enabled\":"<<(trim_nack_ecn_only?"true":"false")
  <<",\"exemptions\":"<<trim_nack_exemptions<<",\"exempt_decreases\":"<<trim_nack_exempt_decreases<<"}\n";
 std::cout<<"{\"event\":\"trim_ecn_summary\",\"enabled\":"<<(trim_gated_ecn?"true":"false")
  <<",\"suppressed_decisions\":"<<trim_ecn_suppressed_decisions
  <<",\"suppressed_marks\":"<<trim_ecn_suppressed_marks
  <<",\"preserved_ce\":"<<trim_ecn_preserved_ce<<"}\n";
}
bool Backend::valid()const{return impl_->model.astra_valid();}
}
