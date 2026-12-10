#include "network_timing.h"
#include "dcqcn_mlx.h"
#include "legacy_dcqcn_profile.h"
#include <string>
static std::string dcqcn_model="dcqcn",dcqcn_feedback="cnp",dcqcn_pacing="reservation";
static bool dcqcn_min_dec_override=false;
static bool source_leaf_ecn=true;
static bool last_hop_ecn=true;
static bool lossy_switch=false;
static unsigned transport_rto_us(){return lossy_switch ? 1000 : 2000;}
#include "adaptive_threshold.h"
static double trim_adaptive_gamma=0,trim_poll_us=2,trim_writeback_us=1;
#include "trim_execution.h"
#include "egress_shared_accounting.h"
#include "snapshot_beta.h"
#include "trim_ecn.h"
static bool trim_gated_ecn=false;
static bool trim_nack_ecn_only=false;
static uint64_t trim_nack_exemptions=0,trim_nack_exempt_decreases=0;
static uint64_t trim_ecn_suppressed_decisions=0,trim_ecn_suppressed_marks=0,trim_ecn_preserved_ce=0;
static pretrim::TrimThresholdPolicy trim_threshold_policy=pretrim::TrimThresholdPolicy::Fixed;
static std::string trim_execution_model="ideal";
static double trim_pfc_poll_us=2,trim_pfc_read_delay_us=1;
static uint32_t trim_ingress_rho_ppm=250000;
static uint64_t trim_ingress_margin_bytes=256*1024;
static bool trim_execution_explicit=false,trim_pfc_poll_explicit=false,trim_pfc_delay_explicit=false,trim_new_policy_explicit=false,trim_legacy_timing_explicit=false;
static pretrim::DcqcnMlxConfig dcqcn_mlx_config;
#include "victim_study_mmu.h"
#include "sender_cap_policy.h"
#include "unordered_transport.h"
#include "receiver_metadata.h"
#include "hybrid_stage_b_dispatch.h"
#include "common_nack_cc.h"
#include "ops_random_entropy.h"
#include "artifact_lb.h"
#include "artifact_cc.h"
#include "uet_nscc.h"
#include "pretrim_flow_control.h"
#include "event_resume.h"
static int pretrim_event_resume=0;
static bool pretrim_fc_enabled=false;
static bool fc_recovery_diagnostics=false;
static bool pretrim_fc_fast_resume=false;
static bool pretrim_fc_extra_probe=false;
static bool blocked_long_diagnostics=false;
static bool event_victim_diagnostics=false;
static bool artifact_lb_enabled=false;
static bool independent_window_cc=false, uet_ecn_profile=false;
static bool hybrid_common_window_cc=false;
static bool reps_mprdma_window_profile=false;
static bool reps_window_iw_bdp=false;
static std::string cc_trace_port;
// Output-only filter. All model observers execute before this predicate.
static bool cc_trace_emit(const std::string&e,const std::string&fields){
 if(cc_trace_port.empty())return true;
 if(e=="trim_execution_config")return true;
 if(e=="trim_execution_sample"||e=="trim_execution_decision"||e=="trim_execution_ingress_gate")return fields.find("\"port\":\""+cc_trace_port+"\"")!=std::string::npos;
 static const std::set<std::string> keep={"config","resolved_config","window_cc_profile","artifact_qp_initial_config","artifact_ack_feedback","artifact_qp_summary","budget_status","summary","flow_complete","rate_change","source_packet_tx","ecn_decision","cnp_send","cnp_arrive","dcqcn_model_summary","dcqcn_nvidia_summary","dcqcn_flow_summary","receiver_audit_summary","pause_summary","switch_budget","PFC_TX","PFC_RX","tx_start","port_enqueue","rto","retransmit"};
 if(!keep.count(e))return false;
 if(e=="port_enqueue"||e=="tx_start")return fields.find("\"port\":\""+cc_trace_port+"\"")!=std::string::npos;
 if(e=="ecn_decision")return fields.find("\"egress_port\":\""+cc_trace_port+"\"")!=std::string::npos;
 return true;
}
static std::string artifact_cc_name="mprdma_cc";
static uint64_t artifact_reps_freeze_ps=10000000000ULL;
static bool light_summary=false;
#define LIGHT_TRACE(e,...) do {if(light_needs(e))trace0(e, ##__VA_ARGS__);} while(0)
static bool hybrid_qp_enabled=false;
static bool hybrid_observation_enabled=false;
static bool unordered_enabled=false;
static std::string unordered_test_fault="none";
static unsigned long long study_hysteresis_bytes = 32768;
// 400G, 1us each direction: 100000B in flight plus packet/control margin.
// 128KiB is conditional on bounded PFC control-queue delay; see headroom audit.
static uint64_t study_headroom_bytes = 128*1024;
static unsigned long long diagnostic_sender_window_psn = 128;
#include <algorithm>
#include <cassert>
static int coupling_observer_mode = 0;
#include <deque>
#include <functional>
#include <fstream>
#include <sstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <vector>
#include "eventlist.h"
#include "pooled_event.h"
#include "network.h"
#include "protocol_wiring.h"
static unsigned long long wiring_end_us = 5000;
using namespace std;
namespace {
const uint64_t KiB=1024,MiB=1024*KiB; const uint32_t PAYLOAD=pretrim::NETWORK_PAYLOAD_BYTES,MEMORY=pretrim::NETWORK_DATA_WIRE_BYTES,WIRE=pretrim::NETWORK_DATA_WIRE_BYTES,HEADER_MEMORY=pretrim::NETWORK_HEADER_BYTES,HEADER_WIRE=pretrim::NETWORK_HEADER_BYTES;
const simtime_picosec PROP=timeFromNs(pretrim::NETWORK_PROPAGATION_NS),PIPELINE=timeFromNs(pretrim::NETWORK_PIPELINE_NS); const linkspeed_bps RATE=speedFromGbps(pretrim::NETWORK_RATE_GBPS);
simtime_picosec us(uint32_t value){return timeFromUs(value);}
struct SimPacket:public pretrim::CommonFeedbackFlags{uint64_t pretrim_episode=0,psn,seq,sack_base=0,sack_mask=0,attempt=0,missing_seq=0,cumulative_ack=0,rejected_psn=0,rejected_seq=0,rejected_attempt=0,pacing_reservation_id=0;double pacing_reserved_rate=0,pacing_reserved_us=0;int flow,src,dst,ingress,spine;uint32_t payload=PAYLOAD,memory=MEMORY,wire=WIRE,entropy=0;uint64_t tx_time_ps=0;uint8_t path_quality=0;bool header=false,retransmit=false,ecn=false,rx_unique=false,ecn_capable=true,native_ce=false,induced_ce=false;string feedback_reason="none";};
enum FlowRole{ROLE_HEALTHY,ROLE_BACKGROUND,ROLE_DIAGNOSTIC};
const char*flow_role_name(FlowRole role){return role==ROLE_HEALTHY?"healthy":(role==ROLE_BACKGROUND?"background":"diagnostic");}
struct MmuPg{uint64_t bytes=0,reserve_used=0,shared_used=0,headroom_used=0,headroom_peak=0;bool xoff=false;};
struct QueuedFrame{string name,port,owner,control_pool;uint32_t wire,memory,reserve=0,shared=0,headroom=0;int ingress,pacing_flow=-1;bool control,mac_control=false,mmu_accounted,trimmed_header=false;function<void()>arrival,on_start;function<bool()>still_needed;shared_ptr<SimPacket>source_packet;};
struct PortState{deque<QueuedFrame>mac_control,control,data;map<int,unsigned> resident_pgs;bool busy=false,pacing_wake_pending=false;uint64_t pacing_wake_epoch=0;simtime_picosec tx_end=0,pacing_wake_at=0;};
struct EndpointState{bool consuming=true,busy=false,pfc=false;double consume_gbps=400;uint64_t rx_bytes=0,pfc_epoch=0;deque<shared_ptr<SimPacket>>rx;};
struct Link{simtime_picosec available=0;}; struct FlowState{pretrim::HybridQpConfig qp_config;string name;FlowRole role;int src,dst,spine,feedback_spine=-1;uint64_t total_payload_bytes=0,acked_payload_bytes=0,packets,acked,next_packet,rx_next=0,outstanding_bytes,max_outstanding_bytes,cnp_generation=0,probe_round=0;set<uint64_t>outstanding_psns,reorder;simtime_picosec start,finish,next_pace=0,last_send=0,next_probe=0,window_block_start=0,window_block_total=0,low_rate_start=0,low_rate_total=0;bool window_blocked=false,low_rate=false;double base_rate,current_rate,target_rate,alpha=0,srtt_us=double(pretrim::NETWORK_RTT_PS)/1000000.;FlowState(string n,FlowRole r,int s,int d,int p,uint64_t c,simtime_picosec st,double rate=0):name(n),role(r),src(s),dst(d),spine(p),packets(c),acked(0),next_packet(0),outstanding_bytes(0),max_outstanding_bytes(0),start(st),finish(0){base_rate=rate>0?rate:(r==ROLE_BACKGROUND?320.0/12.0:100.0);current_rate=target_rate=base_rate;}};
class Experiment{
 string traffic_csv;double fault_consume_gbps=0;bool omit_mmu_samples=false;
 set<string> coupling_observed_hops;
 map<string,uint64_t> coupling_shared_peaks;map<string,map<int,uint64_t>> coupling_pg_peaks;map<int,double> coupling_root_activity;map<uint64_t,string> coupling_psn_flow;string coupling_last_risk;
 EventList&ev;string group,scenario,cc,trim_ce,trim_mode,pretrim_gate,trim_scope,lb="ecmp",protocol="dcqcn",reliable_transport="legacy_selective_rto",trim_feedback="missing_ce_path_v1",topology_profile="legacy32";int seed;bool trim_induced_ce=false;bool compact_trace=false,metrics_only=false,reps_trim_freezing_extension=true,pretrim,late_trim,paused_gate,fault,consuming=true,consuming_busy=false,leaf_paused=false,nic_pfc=false,leaf_drain_scheduled=false;
 uint32_t leaf_count=4,spine_count=8,nics_per_leaf=8,nic_count=32,leaf_physical_ports=16,spine_physical_ports=4;
 uint32_t pause_duration_us=200,fault_start_us=50,healthy_start_us=100,background_senders=12,control_servers=1,control_queue_packets=4096,gate_probe_active_spines=8;uint64_t background_packets=256,trim_threshold_bytes=100*KiB,leaf_total_bytes=8*MiB,spine_total_bytes=2*MiB,nic_rx_capacity_bytes=512*KiB,rx_shared_entries=4096;double background_source_rate=0,mprdma_probe_probability=0.01,control_service_ns=7.8125;
 uint64_t leaf_ecn_kmin=8*KiB,leaf_ecn_kmax=16*KiB,spine_ecn_kmin=8*KiB,spine_ecn_kmax=16*KiB,ecn_seed=0;double ecn_pmax=1.0;
 uint64_t next_psn=1,offered=0,delivered=0,receiver_unique_admitted=0,application_available=0,retransmit_bytes=0,physical=0,leaf_data_bytes=0,control_bytes=0,rx_bytes=0,trim_count=0,pfc_events=0,control_drops=0,ecn_marks=0,cnp_events=0,rate_changes=0,rx_capacity_rejections=0,control_process_enqueued=0,control_process_completed=0,control_process_dropped=0,control_process_peak=0;long double control_wait_ns_total=0;int64_t min_margin=INT64_MAX;map<pair<string,string>,uint64_t>retransmit_cause_bytes,retransmit_cause_packets;map<string,uint64_t>role_original_bytes,role_trim,role_duplicate_trim,role_distance_overflow,role_resource_overflow,role_capacity_overflow,role_rto;
 map<int,uint64_t>ingress_bytes;map<int,bool>ingress_paused,spine_paused;map<int,uint64_t>spine_pfc_epoch;map<int,simtime_picosec>last_cnp,spine_pause_start,spine_pause_total;map<uint64_t,uint64_t>rto_epoch,nack_epoch,retrans_epoch,latest_retrans_attempt,latest_nack_attempt;uint64_t leaf_pfc_epoch=0,rto_events=0,nack_events=0,control_peak=0,reorder_entries=0,reorder_peak=0,reorder_overflows=0,retransmit_requests=0,retransmit_coalesced=0,retransmit_cancelled=0,duplicate_full_arrivals=0,window_block_events=0,max_switch_queue=0,pfc_refresh_frames=0,gate_q0=UINT64_MAX,gate_max_data=0,gate_xoff=0,gate_other_bytes=0,header_physical_peak=0,physical_peak=0,mmu_budget_violations=0,admission_drops=0,headroom_allocations=0;simtime_picosec first_fabric_xoff=0;map<string,Link>links;map<string,uint64_t>control_queued,switch_queue_bytes,switch_mmu_bytes,switch_mmu_peak,port_peak_bytes;deque<shared_ptr<SimPacket>>leaf_data,nic_rx;set<uint64_t>delivered_psn,nack_pending,unique_trimmed,retrans_pending,retrans_inflight;set<int>pfc_affected_ports;vector<FlowState>flows;
 map<string,map<int,MmuPg>>switch_pgs;map<string,bool>data_port_paused;map<string,uint64_t>port_pfc_epoch;map<string,simtime_picosec>port_pause_start,port_pause_total;map<string,PortState>ports;bool suppress_generic_accounting=false;
 map<int,EndpointState>endpoints;vector<int>pause_nics{28};vector<uint32_t>pause_offsets_us{0};
 map<string,uint64_t>gate_q0_by_port,gate_peak_by_port;
 map<string,bool>link_down;map<string,uint64_t>link_failure_generation;set<int>notified_bad_spines,previously_notified_spines;string fault_port="spine0-leaf3";uint32_t link_down_us=30,link_up_us=80,link_notify_delay_us=0;
 map<int,uint64_t>recovery_burst_epoch;map<uint64_t,simtime_picosec>packet_first_tx;
 uint64_t probe_check_events=0,probe_credit_eligible=0,probe_rtt_filtered=0,probe_random_samples=0,probe_sample_successes=0,probe_tx_start=0,probe_acks=0,probe_paths_reenabled=0;set<uint64_t>probe_psns,probe_tx_seen;
 uint64_t serializer_overlap_violations=0,paused_tx_start_violations=0,headroom_violations=0,max_pg_headroom_used=0,queued_frames=0,inflight_frames=0;
 bool jct_mode=false;int jct_round=0;uint64_t jct_round_pending=0;simtime_picosec jct_round_start=0,jct_start=0,jct_finish=0;vector<double>round_cct_us;
 pretrim::RxMetadataBudgets rx_metadata_budget{4096};pretrim::RejectedFeedbackDeduper rejected_feedback_deduper;uint64_t rx_window_psn=64;map<int,unique_ptr<pretrim::TransportRxWindow>>rx_windows;map<int,unique_ptr<pretrim::FiniteRxRecovery>>finite_rx_recovery;map<int,unique_ptr<pretrim::MpRdmaState>>mprdma_states;map<int,unique_ptr<pretrim::RepsState>>reps_states;map<int,unique_ptr<pretrim::GlbApproxState>>glb_states;map<int,unique_ptr<pretrim::DcqcnState>>dcqcn_states;map<int,unique_ptr<pretrim::RxPayloadCapacity>>endpoint_payload_capacity;map<int,unique_ptr<pretrim::ControlServerSchedule>>endpoint_control_server;map<pair<int,uint64_t>,shared_ptr<SimPacket>>original_packets;set<pair<uint64_t,uint64_t>>trim_ce_responded;set<pair<uint64_t,string>>nack_reason_sent;
 bool common_cc(int id)const{return qp_lb(id)!="ecmp"&&!artifact_qp(id)&&unordered_enabled&&hybrid_qp_enabled&&flows.at(id).role!=ROLE_BACKGROUND;}
 map<int,unique_ptr<pretrim::CommonNackCc>> common_cc_states;
 const string&qp_protocol(int id)const{return flows.at(id).qp_config.protocol;}
 const string&qp_cc(int id)const{return flows.at(id).qp_config.cc;}
 const string&qp_lb(int id)const{return flows.at(id).qp_config.lb;}
 #include "artifact_events.inc"
#include "dcqcn_lb_events.inc"
#include "dcqcn_mlx_events.inc"
pretrim::LegacyDcqcnProfile legacy_profile() const {return pretrim::legacy_dcqcn_profile(dcqcn_model);}
#include "dcqcn_legacy_timer_events.inc"
#include "dcqcn_pacing.inc"
 #include "unordered_events.inc"
 #include "pretrim_fc_events.inc"
 #include "event_resume_events.inc"
 map<int,uint64_t> nic_metadata_used,nic_metadata_peak,nic_metadata_rejects;
 uint64_t rx_accounting_checks=0,rx_accounting_violations=0,metadata_cross_nic_rejections=0;
 void observe_rx_metadata(int nic,uint64_t before,uint64_t after,pretrim::RxResult result){
  if(after>=before)nic_metadata_used[nic]+=after-before;else nic_metadata_used[nic]-=before-after;
  nic_metadata_peak[nic]=max(nic_metadata_peak[nic],nic_metadata_used[nic]);
  if(result==pretrim::RxResult::RESOURCE_OVERFLOW){nic_metadata_rejects[nic]++;if(!rx_metadata_budget.per_nic()&&rx_metadata_budget.used()>nic_metadata_used[nic])metadata_cross_nic_rejections++;}
  if(after!=before||result==pretrim::RxResult::RESOURCE_OVERFLOW)LIGHT_TRACE("rx_metadata_sample","\"nic\":"+to_string(nic)+",\"nic_used\":"+to_string(nic_metadata_used[nic])+",\"global_used\":"+to_string(rx_metadata_budget.used())+",\"global_capacity\":"+to_string(rx_metadata_budget.total_capacity(nic_count))+",\"resource_rejected\":"+(result==pretrim::RxResult::RESOURCE_OVERFLOW?"true":"false"));
 }
 void check_rx_accounting(int nic){
  rx_accounting_checks++;EndpointState&e=endpoints[nic];uint64_t resident=0,global_rx=0,metadata=0;set<uint64_t>seen;bool unique=true;
  for(auto&p:e.rx){resident+=p->memory;if(!seen.insert(p->psn).second)unique=false;}
  for(auto&v:endpoints)global_rx+=v.second.rx_bytes;for(auto&v:nic_metadata_used)metadata+=v.second;
  uint64_t used=endpoint_payload_capacity.count(nic)?endpoint_payload_capacity[nic]->used():0;
  bool valid=unique&&resident==e.rx_bytes&&resident==used&&used<=nic_rx_capacity_bytes&&global_rx==rx_bytes&&metadata==rx_metadata_budget.used()&&(!rx_metadata_budget.per_nic()||(rx_metadata_budget.nic_used(nic)==nic_metadata_used[nic]&&nic_metadata_used[nic]<=rx_metadata_budget.capacity()));
  if(!valid)rx_accounting_violations++;
  LIGHT_TRACE("nic_rx_accounting","\"nic\":"+to_string(nic)+",\"resident_bytes\":"+to_string(resident)+",\"logical_bytes\":"+to_string(e.rx_bytes)+",\"capacity_used\":"+to_string(used)+",\"valid\":"+(valid?"true":"false"));
 }
 void emit_receiver_audit(){
  for(auto&v:endpoints){check_rx_accounting(v.first);LIGHT_TRACE("nic_receiver_summary","\"nic\":"+to_string(v.first)+",\"metadata_peak\":"+to_string(nic_metadata_peak[v.first])+",\"metadata_final\":"+to_string(nic_metadata_used[v.first])+",\"resource_rejections\":"+to_string(nic_metadata_rejects[v.first])+",\"rx_final\":"+to_string(v.second.rx_bytes));}
  LIGHT_TRACE("receiver_audit_summary","\"rx_accounting_checks\":"+to_string(rx_accounting_checks)+",\"rx_accounting_violations\":"+to_string(rx_accounting_violations)+",\"metadata_scope\":\""+string(rx_metadata_budget.per_nic()?"per_nic":"experiment_global")+"\",\"metadata_capacity\":4096,\"cross_nic_resource_rejections\":"+to_string(metadata_cross_nic_rejections));
 }
 uint64_t pacing_reservation_serial=0;map<int,simtime_picosec>nic_last_data_tx;map<int,uint32_t>nic_last_data_wire;
 simtime_picosec first_actual_trim=0;
 int leaf_of_nic(int nic)const{return nic/(int)nics_per_leaf;}int nic_offset(int nic)const{return nic%(int)nics_per_leaf;}int spine_ingress_base()const{return nics_per_leaf;}
 void schedule(simtime_picosec at,function<void()>fn){pretrim::PooledEvent::schedule(ev,at,std::move(fn));} int ecmp(int s,int d)const{uint64_t x=(uint64_t)(uint32_t)seed*0x9e3779b97f4a7c15ULL^(uint64_t)(s+1)*0xbf58476d1ce4e5b9ULL^(uint64_t)(d+1)*0x94d049bb133111ebULL;x^=x>>30;x*=0xbf58476d1ce4e5b9ULL;x^=x>>27;return(x^(x>>31))%8;}
 simtime_picosec serialization(uint32_t b)const{return(simtime_picosec)((double)b*8e12/(double)RATE);}
 void process_nic_control(int nic,const string&kind,function<void()>done){
  if(!endpoint_control_server.count(nic))endpoint_control_server[nic].reset(new pretrim::ControlServerSchedule(control_servers,(uint64_t)ceil(control_service_ns),control_queue_packets));
  uint64_t now_ns=(uint64_t)llround(timeAsUs(ev.now())*1000.0);auto ticket=endpoint_control_server[nic]->enqueue(now_ns);
  if(!ticket.accepted){control_process_dropped++;LIGHT_TRACE("nic_control_process_drop","\"nic\":"+to_string(nic)+",\"kind\":\""+kind+"\"");return;}
  control_process_enqueued++;control_process_peak=max<uint64_t>(control_process_peak,endpoint_control_server[nic]->peak_in_system());control_wait_ns_total+=ticket.start_ns-ticket.enqueue_ns;
  LIGHT_TRACE("nic_control_process_enqueue","\"nic\":"+to_string(nic)+",\"kind\":\""+kind+"\",\"start_ns\":"+to_string(ticket.start_ns)+",\"finish_ns\":"+to_string(ticket.finish_ns)+",\"wait_ns\":"+to_string(ticket.start_ns-ticket.enqueue_ns));
  schedule(ev.now()+timeFromNs(ticket.finish_ns-now_ns),[this,nic,kind,done](){control_process_completed++;LIGHT_TRACE("nic_control_process_complete","\"nic\":"+to_string(nic)+",\"kind\":\""+kind+"\"");done();});
 }
 uint64_t mix64(uint64_t x)const{x+=0x9e3779b97f4a7c15ULL;x=(x^(x>>30))*0xbf58476d1ce4e5b9ULL;x=(x^(x>>27))*0x94d049bb133111ebULL;return x^(x>>31);}
 struct EcnPortStats{uint64_t decisions=0,below_min=0,ramp=0,above_max=0,local_marks=0,new_ce_marks=0,qmax=0;long double qsum=0;};
 map<string,EcnPortStats> ecn_port_stats;
 bool maybe_mark_ecn(shared_ptr<SimPacket>p,const string&owner,const string&port,uint64_t q){
  bool leaf=owner.find("leaf")==0;
  uint64_t kmin=leaf?leaf_ecn_kmin:spine_ecn_kmin,kmax=leaf?leaf_ecn_kmax:spine_ecn_kmax;
  p->path_quality=max<uint8_t>(p->path_quality,(uint8_t)min<uint64_t>(3,q/max<uint64_t>(1,kmin)));
  // HPCC/ConWeave boundaries; q is the remaining queue after this dequeue.
  double probability=q<=kmin?0.0:(q>kmax?1.0:ecn_pmax*(double)(q-kmin)/(double)(kmax-kmin));
  auto&stats=ecn_port_stats[port];uint64_t draw=++stats.decisions,salt=0;
  for(char c:port)salt=mix64(salt^(unsigned char)c);
  // Independent, seeded counter stream per port, fresh for every decision/attempt.
  double sample=(double)(mix64(ecn_seed^salt^mix64(draw))>>11)*(1.0/9007199254740992.0);
  bool before=p->ecn,mark=sample<probability;
  const auto gate=trim_observed.find(port);
  const bool suppress=trim_gated_ecn&&pretrim&&leaf&&port.find("-nic")!=string::npos&&
   pretrim::uses_ingress_gate(trim_threshold_policy)&&gate!=trim_observed.end()&&gate->second.ingress_gate.active;
  if(suppress){++trim_ecn_suppressed_decisions;trim_ecn_suppressed_marks+=mark;trim_ecn_preserved_ce+=before;}
  mark=pretrim::trim_ecn_local_mark(trim_gated_ecn,suppress,mark);
  stats.below_min+=q<=kmin;stats.ramp+=q>kmin&&q<=kmax;stats.above_max+=q>kmax;
  stats.local_marks+=mark;stats.new_ce_marks+=mark&&!before;stats.qsum+=q;stats.qmax=max(stats.qmax,q);
  if(mark&&!p->ecn){p->ecn=true;ecn_marks++;}
  LIGHT_TRACE("ecn_decision","\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"switch\":\""+owner+"\",\"egress_port\":\""+port+"\",\"phase\":\"post_dequeue\",\"queue_bytes\":"+to_string(q)+",\"kmin_bytes\":"+to_string(kmin)+",\"kmax_bytes\":"+to_string(kmax)+",\"pmax\":"+to_string(ecn_pmax)+",\"mark_probability\":"+to_string(probability)+",\"sample\":"+to_string(sample)+",\"draw_index\":"+to_string(draw)+",\"ce_before\":"+(before?"true":"false")+",\"ce_after\":"+(p->ecn?"true":"false")+",\"marked\":"+(mark?"true":"false"));
  if(mark&&!before)LIGHT_TRACE("ecn_mark","\"psn\":"+to_string(p->psn)+",\"switch\":\""+owner+"\",\"egress_port\":\""+port+"\",\"queue_bytes\":"+to_string(q));
  return mark;
 }
 void mark_switch_dequeue(shared_ptr<SimPacket>p,const string&owner,const string&port){
  if(p->header||owner=="endpoint")return;
  if(owner.find("leaf")==0&&!(port.find("-nic")!=string::npos?last_hop_ecn:source_leaf_ecn))return;
  maybe_mark_ecn(p,owner,port,switch_queue_bytes[port]);
 }
 #include "sender_cap_resources.inc"
 // WINDOW_OBSERVER_BEGIN
 struct WindowObservation {
  uint64_t observed_payload_bytes=0,total_payload_bytes=0;
  uint64_t next_seq=0,ack_base=0,max_count=0,max_reserved_span=0,max_physical_span=0,max_rx_distance=0,overflow_nacks=0,overflow_nack_arrivals=0,distance_rejects=0,max_span_psn=0,max_span_seq=0,max_span_base=0;
  double max_span_time_us=0;set<uint64_t>unacked;
 };
 map<string,WindowObservation> window_observations;
 map<uint64_t,pair<string,uint64_t>> window_packet_sequences;
 uint64_t window_observation_violations=0;
 uint64_t window_other_egress_peak=0,window_uplink_peak=0;double window_other_peak_us=0;map<string,uint64_t>window_other_at_peak;
 void observe_window(simtime_picosec at,const string&e,const string&f){
  if(e=="port_enqueue"){
   if(f.find("\"port\":\"leaf7-")==string::npos)return;
   uint64_t other=0,up=0;for(const auto&v:switch_queue_bytes)if(v.first.find("leaf7-")==0&&v.first!="leaf7-nic112"){other+=v.second;if(v.first.find("leaf7-spine")==0)up+=v.second;}
   window_uplink_peak=max(window_uplink_peak,up);if(other>window_other_egress_peak){window_other_egress_peak=other;window_other_peak_us=timeAsUs(at);window_other_at_peak.clear();for(const auto&v:switch_queue_bytes)if(v.first.find("leaf7-")==0&&v.first!="leaf7-nic112")window_other_at_peak[v.first]=v.second;}return;
  }
  if(e!="packet_path"&&e!="packet_send"&&e!="ack_arrive"&&e!="source_packet_tx"&&e!="rx_unique_admit"&&e!="rx_window_overflow"&&e!="nack_send"&&e!="nack_arrive"&&e!="summary")return;
  auto text=[&f](const string&name){string key="\""+name+"\":\"";size_t a=f.find(key);if(a==string::npos)return string();a+=key.size();return f.substr(a,f.find('"',a)-a);};
  auto number=[&f](const string&name){string key="\""+name+"\":";size_t a=f.find(key);return a==string::npos?0ULL:stoull(f.substr(a+key.size()));};
  if(e=="packet_path"){string name=text("flow");auto&w=window_observations[name];window_packet_sequences[number("psn")]=make_pair(name,w.next_seq++);return;}
  if(e=="summary"){
   cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<timeAsUs(at)<<",\"event\":\"observer_other_egress_summary\",\"simultaneous_other_data_peak_bytes\":"<<window_other_egress_peak<<",\"simultaneous_uplink_data_peak_bytes\":"<<window_uplink_peak<<",\"other_peak_us\":"<<window_other_peak_us<<",\"queues_at_other_peak\":[";bool sep=false;for(const auto&v:window_other_at_peak){if(sep)cout<<",";sep=true;cout<<"{\"port\":\""<<v.first<<"\",\"bytes\":"<<v.second<<"}";}cout<<"]}\n";
   cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<timeAsUs(at)<<",\"event\":\"observer_window_summary\",\"violations\":"<<window_observation_violations<<",\"qps\":[";
   bool comma=false;for(const auto&v:window_observations){const auto&w=v.second;if(comma)cout<<",";comma=true;
    cout<<"{\"flow\":\""<<v.first<<"\",\"max_unacked_packets\":"<<w.max_count<<",\"max_reserved_span_packets\":"<<w.max_reserved_span<<",\"max_physical_span_packets\":"<<w.max_physical_span<<",\"max_physical_distance_psn\":"<<(w.max_physical_span?w.max_physical_span-1:0)<<",\"max_receiver_distance_psn\":"<<w.max_rx_distance<<",\"distance_rejections\":"<<w.distance_rejects<<",\"overflow_nack_sent\":"<<w.overflow_nacks<<",\"overflow_nack_arrived\":"<<w.overflow_nack_arrivals<<",\"max_span_psn\":"<<w.max_span_psn<<",\"max_span_seq\":"<<w.max_span_seq<<",\"max_span_ack_base\":"<<w.max_span_base<<",\"max_span_time_us\":"<<w.max_span_time_us<<",\"unacked_final\":"<<w.unacked.size()<<",\"next_seq_final\":"<<w.next_seq<<",\"cumulative_ack_final\":"<<w.ack_base<<"}";
   }cout<<"]}\n";return;
  }
  uint64_t psn=e=="rx_window_overflow"?number("rejected_psn"):number("psn");auto packet=window_packet_sequences.find(psn);if(packet==window_packet_sequences.end()){if(!(unordered_enabled&&psn==0&&e=="nack_send"))window_observation_violations++;return;}
  WindowObservation&w=window_observations[packet->second.first];uint64_t seq=packet->second.second,span=seq>=w.ack_base?seq-w.ack_base+1:0;
  if(e=="packet_send"){
   // Passive observer: maintain the exact byte sum incrementally. Re-summing
   // the whole unacked flight on every send made large DCQCN flows quadratic.
   if(!w.total_payload_bytes)for(const auto&flow:flows)if(flow.name==packet->second.first){w.total_payload_bytes=flow.total_payload_bytes;break;}
   if(w.unacked.insert(psn).second)w.observed_payload_bytes+=pretrim::packet_payload(w.total_payload_bytes,seq);
   w.max_count=max<uint64_t>(w.max_count,w.unacked.size());w.max_reserved_span=max(w.max_reserved_span,span);
   if(w.observed_payload_bytes!=number("outstanding_bytes"))window_observation_violations++;
  }
  else if(e=="ack_arrive"){
   w.ack_base=max<uint64_t>(w.ack_base,number("cumulative_ack"));
   if(w.unacked.erase(psn))w.observed_payload_bytes-=pretrim::packet_payload(w.total_payload_bytes,seq);
  }
  else if(e=="source_packet_tx"){if(span>w.max_physical_span){w.max_physical_span=span;w.max_span_psn=psn;w.max_span_seq=seq;w.max_span_base=w.ack_base;w.max_span_time_us=timeAsUs(at);}}
  else if(e=="rx_unique_admit")w.max_rx_distance=max<uint64_t>(w.max_rx_distance,number("ooo_distance"));
  else if(e=="rx_window_overflow"){uint64_t arrival=number("rejected_seq"),base=number("missing_seq");w.max_rx_distance=max<uint64_t>(w.max_rx_distance,arrival>=base?arrival-base:0);if(text("reason")=="distance")w.distance_rejects++;}
  else if(e=="nack_send"||e=="nack_arrive"){string reason=text("direct_reason");if(reason=="psn_distance_overflow"||reason=="shared_rx_resource_exhaustion"||reason=="nic_rx_capacity_exhaustion"){if(e=="nack_send")w.overflow_nacks++;else w.overflow_nack_arrivals++;}}
 }
 // WINDOW_OBSERVER_END
 // PAIRED_OBSERVER_BEGIN
 map<string,uint64_t>paired_header_bytes,paired_header_port_peak,paired_header_pool_bytes,paired_header_pool_peak;
 map<string,deque<pair<simtime_picosec,uint64_t>>>paired_header_fifo;
 uint64_t paired_header_peak=0,paired_header_total=0,paired_observer_violations=0;double paired_header_max_wait=0;
 map<string,pair<double,double>>paired_pause_active;
 map<string,vector<pair<double,double>>>paired_pause_closed,paired_flow_wait,paired_flow_fabric_wait;
 map<string,double>paired_wait_sum,paired_queue_sum,paired_queue_max;
 double paired_union(vector<pair<double,double>> intervals){
  sort(intervals.begin(),intervals.end());double total=0,a=0,b=0;bool have=false;
  for(const auto&v:intervals){if(!have){a=v.first;b=v.second;have=true;}else if(v.first<=b)b=max(b,v.second);else{total+=b-a;a=v.first;b=v.second;}}
  return total+(have?b-a:0);
 }
 void observe_paired(simtime_picosec at,const string&e,const string&f){
  if(e!="port_enqueue"&&e!="tx_start"&&e!="packet_hop_tx_start"&&e!="PFC_RX"&&e!="NIC_PFC_RX"&&e!="upstream_pfc_expire"&&e!="leaf_pfc_expire"&&e!="summary")return;
  auto text=[&f](const string&name){string key="\""+name+"\":\"";size_t a=f.find(key);if(a==string::npos)return string();a+=key.size();return f.substr(a,f.find('"',a)-a);};
  auto number=[&f](const string&name){string key="\""+name+"\":";size_t a=f.find(key);return a==string::npos?0ULL:stoull(f.substr(a+key.size()));};
  auto real=[&f](const string&name){string key="\""+name+"\":";size_t a=f.find(key);return a==string::npos?0.0:stod(f.substr(a+key.size()));};
  double t=timeAsUs(at);
  if(e=="port_enqueue"||e=="tx_start"){
   if(f.find("\"trimmed_header\":true")==string::npos||text("priority")!="control")return;
   string port=text("port"),pool=port.substr(0,port.find('-'));uint64_t memory=e=="port_enqueue"?number("memory_bytes"):HEADER_MEMORY;
   if(e=="port_enqueue"){paired_header_fifo[port].push_back(make_pair(at,memory));paired_header_bytes[port]+=memory;paired_header_total+=memory;paired_header_pool_bytes[pool]+=memory;paired_header_pool_peak[pool]=max(paired_header_pool_peak[pool],paired_header_pool_bytes[pool]);paired_header_port_peak[port]=max(paired_header_port_peak[port],paired_header_bytes[port]);paired_header_peak=max(paired_header_peak,paired_header_total);}
   else{if(paired_header_fifo[port].empty()){paired_observer_violations++;return;}auto item=paired_header_fifo[port].front();paired_header_fifo[port].pop_front();if(item.second!=memory||paired_header_bytes[port]<memory||paired_header_pool_bytes[pool]<memory||paired_header_total<memory){paired_observer_violations++;return;}paired_header_bytes[port]-=memory;paired_header_pool_bytes[pool]-=memory;paired_header_total-=memory;paired_header_max_wait=max(paired_header_max_wait,timeAsUs(at-item.first));}return;
  }
  if(e=="PFC_RX"||e=="NIC_PFC_RX"||e=="upstream_pfc_expire"||e=="leaf_pfc_expire"){
   string port=e=="PFC_RX"?text("paused_port"):text("port");bool on=(e=="PFC_RX"||e=="NIC_PFC_RX")&&f.find("\"xoff\":true")!=string::npos;auto it=paired_pause_active.find(port);
   if(it!=paired_pause_active.end()){double start=it->second.first,end=it->second.second;paired_pause_active.erase(it);if(end<t){paired_pause_closed[port].push_back(make_pair(start,end));start=t;}if(on)paired_pause_active[port]=make_pair(start,max(end,t+8.0));else if(min(end,t)>start)paired_pause_closed[port].push_back(make_pair(start,min(end,t)));}
   else if(on)paired_pause_active[port]=make_pair(t,t+8.0);return;
  }
  if(e=="packet_hop_tx_start"){
   string flow=text("flow");/* Every named QP has actual pause and backlog coverage. */
   string port=text("hop");double wait=real("queue_wait_us"),begin=t-wait;paired_queue_sum[flow]+=wait;paired_queue_max[flow]=max(paired_queue_max[flow],wait);
   auto add=[&](double a,double b){a=max(a,begin);b=min(b,t);if(b>a){paired_wait_sum[flow]+=b-a;paired_flow_wait[flow].push_back(make_pair(a,b));if(port.find("spine")!=string::npos)paired_flow_fabric_wait[flow].push_back(make_pair(a,b));}};
   auto closed=paired_pause_closed.find(port);if(closed!=paired_pause_closed.end())for(const auto&v:closed->second)add(v.first,v.second);
   auto active=paired_pause_active.find(port);if(active!=paired_pause_active.end())add(active->second.first,active->second.second);return;
  }
  cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<t<<",\"event\":\"observer_paired_summary\",\"violations\":"<<paired_observer_violations<<",\"header_waiting_peak_bytes\":"<<paired_header_peak<<",\"header_waiting_final_bytes\":"<<paired_header_total<<",\"header_max_wait_us\":"<<paired_header_max_wait<<",\"header_ports\":[";
  bool comma=false;for(const auto&v:paired_header_port_peak){if(comma)cout<<",";comma=true;cout<<"{\"port\":\""<<v.first<<"\",\"peak_bytes\":"<<v.second<<"}";}
  cout<<"],\"header_pools\":[";comma=false;for(const auto&v:paired_header_pool_peak){if(comma)cout<<",";comma=true;cout<<"{\"pool\":\""<<v.first<<"\",\"peak_bytes\":"<<v.second<<"}";}
  cout<<"],\"flow_waits\":[";comma=false;for(const auto&v:paired_queue_sum){if(comma)cout<<",";comma=true;cout<<"{\"flow\":\""<<v.first<<"\",\"queue_wait_sum_us\":"<<v.second<<",\"max_packet_queue_wait_us\":"<<paired_queue_max[v.first]<<",\"packet_pause_wait_sum_us\":"<<paired_wait_sum[v.first]<<",\"pause_wait_union_us\":"<<paired_union(paired_flow_wait[v.first])<<",\"fabric_pause_wait_union_us\":"<<paired_union(paired_flow_fabric_wait[v.first])<<"}";}cout<<"]}\n";
 }
 // PAIRED_OBSERVER_END
 #include "light_hybrid_observer.h"
 #include "blocked_long_observer.inc"
 #include "event_victim_observer.inc"
 // STUDY_OBSERVER_BEGIN: read-only, never changes protocol or MMU state.
 struct StudyQp {
  uint64_t data_max=0,header_max=0,headers=0,full_arrivals=0;
  map<uint64_t,uint64_t> data_hist,header_hist;
 };
 map<int,StudyQp> study_qps;
 map<uint64_t,simtime_picosec> study_gap_start;
 map<string,int> study_flow_ids;
 uint64_t study_hysteresis_clamps=0;
 void study_data_arrival(shared_ptr<SimPacket> p,uint64_t base) {
  uint64_t distance=p->seq>=base?p->seq-base:0;
  auto&q=study_qps[p->flow];q.full_arrivals++;q.data_max=max(q.data_max,distance);q.data_hist[distance]++;
  if(!light_summary)cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<timeAsUs(ev.now())<<",\"event\":\"study_data_arrival\",\"flow\":\""<<flows[p->flow].name<<"\",\"psn\":"<<p->psn<<",\"seq\":"<<p->seq<<",\"base\":"<<base<<",\"distance\":"<<distance<<",\"attempt\":"<<p->attempt<<"}\n";
 }
 void observe_study(simtime_picosec at,const string&e,const string&f) {
  if(e=="switch_mmu_check"){
   auto pos=f.find("\"xoff\":");if(pos!=string::npos&&stoull(f.substr(pos+7))<8192+study_hysteresis_bytes)study_hysteresis_clamps++;
   return;
  }
  if(e!="trim"&&e!="header_arrive"&&e!="rx_unique_admit"&&e!="summary")return;
  if(e=="summary"){
   cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<timeAsUs(at)<<",\"event\":\"study_receiver_summary\",\"pfc_hysteresis_bytes\":"<<study_hysteresis_bytes<<",\"xon_floor_bytes\":8192,\"xon_clamped_checks\":"<<study_hysteresis_clamps<<",\"unfilled_trimmed_psns\":"<<study_gap_start.size()<<",\"qps\":[";
   bool comma=false;for(const auto&v:study_qps){if(comma)cout<<",";comma=true;auto&q=v.second;
    cout<<"{\"flow\":\""<<flows[v.first].name<<"\",\"full_arrivals\":"<<q.full_arrivals<<",\"header_arrivals\":"<<q.headers<<",\"data_max_distance\":"<<q.data_max<<",\"header_max_distance\":"<<q.header_max<<",\"data_hist\":[";
    bool c=false;for(const auto&z:q.data_hist){if(c)cout<<",";c=true;cout<<"["<<z.first<<","<<z.second<<"]";}cout<<"],\"header_hist\":[";c=false;for(const auto&z:q.header_hist){if(c)cout<<",";c=true;cout<<"["<<z.first<<","<<z.second<<"]";}cout<<"]}";
   }cout<<"]}\n";return;
  }
  auto pos=f.find("\"psn\":");if(pos==string::npos)return;uint64_t psn=stoull(f.substr(pos+6));
  auto packet=window_packet_sequences.find(psn);if(packet==window_packet_sequences.end())return;
  const string&name=packet->second.first;uint64_t seq=packet->second.second;
  if(!study_flow_ids.count(name))for(size_t i=0;i<flows.size();i++)if(flows[i].name==name){study_flow_ids[name]=(int)i;break;}
  int id=study_flow_ids.at(name);
  if(e=="trim"){if(!study_gap_start.count(psn))study_gap_start[psn]=at;return;}
  if(e=="header_arrive"){
   uint64_t base=rx_windows.at(id)->next_expected(),distance=seq>=base?seq-base:0;auto&q=study_qps[id];q.headers++;q.header_max=max(q.header_max,distance);q.header_hist[distance]++;
   if(!light_summary)cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<timeAsUs(at)<<",\"event\":\"study_header_arrival\",\"flow\":\""<<name<<"\",\"psn\":"<<psn<<",\"seq\":"<<seq<<",\"base\":"<<base<<",\"distance\":"<<distance<<",\"payload_accepted\":false}\n";
  }else if(study_gap_start.count(psn)){
   if(!light_summary)cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<timeAsUs(at)<<",\"event\":\"study_gap_recovered\",\"flow\":\""<<name<<"\",\"psn\":"<<psn<<",\"seq\":"<<seq<<",\"first_trim_us\":"<<timeAsUs(study_gap_start[psn])<<",\"duration_us\":"<<timeAsUs(at-study_gap_start[psn])<<"}\n";
   study_gap_start.erase(psn);
  }
 }
 // STUDY_OBSERVER_END

 void trace(simtime_picosec at,const string&e,const string&f=""){vd_observe(at,e,f);observe_blocked_long(at,e,f);light_observe(at,e,f);observe_sender_cap_resources(at,e);observe_window(at,e,f);observe_paired(at,e,f);observe_study(at,e,f);if(coupling_observer_mode){
 if(coupling_observer_mode==3){
  auto text=[&f](const string&name){string key="\""+name+"\":\"";size_t a=f.find(key);if(a==string::npos)return string();a+=key.size();return f.substr(a,f.find('"',a)-a);};
  auto number=[&f](const string&name){string key="\""+name+"\":";size_t a=f.find(key);return a==string::npos?0ULL:stoull(f.substr(a+key.size()));};
  if(e=="mmu_allocate"||e=="mmu_release"){string owner=text("switch");auto it=switch_pgs.find(owner);if(it!=switch_pgs.end()){coupling_shared_peaks[owner]=max(coupling_shared_peaks[owner],mmu_shared_used(owner));for(const auto&pg:it->second)coupling_pg_peaks[owner][pg.first]=max(coupling_pg_peaks[owner][pg.first],pg.second.bytes);}}
  if(e=="packet_path"&&text("flow").find("-to-112")!=string::npos)coupling_psn_flow[number("psn")]=text("flow");
  if(e=="trim"){
   string port=text("egress_port");auto own=switch_pgs.find(text("trim_switch"));
   cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<timeAsUs(at)<<",\"event\":\"observer_trim_snapshot\",\"flow\":\""<<coupling_psn_flow[number("psn")]<<"\",\"trim\":{"<<f<<"},\"risk\":{"<<coupling_last_risk<<"},\"shared_free\":"<<(mmu_shared_capacity("leaf7")-mmu_shared_used("leaf7"))<<",\"pgs\":[";
   bool comma=false;if(own!=switch_pgs.end())for(const auto&pg:own->second){if(comma)cout<<",";comma=true;cout<<"{\"ingress\":"<<pg.first<<",\"bytes\":"<<pg.second.bytes<<",\"reserve\":"<<pg.second.reserve_used<<",\"shared\":"<<pg.second.shared_used<<",\"headroom\":"<<pg.second.headroom_used<<",\"xoff\":"<<(pg.second.xoff?"true":"false")<<"}";}
   map<int,uint64_t> resident;auto p=ports.find(port);if(p!=ports.end())for(const auto&frame:p->second.data)resident[frame.ingress]+=frame.memory;
   cout<<"],\"resident\":[";comma=false;for(const auto&v:resident){if(comma)cout<<",";comma=true;cout<<"{\"ingress\":"<<v.first<<",\"bytes\":"<<v.second<<"}";}
   cout<<"],\"recent\":[";comma=false;for(const auto&v:coupling_root_activity){if(comma)cout<<",";comma=true;cout<<"{\"ingress\":"<<v.first<<",\"time_us\":"<<v.second<<"}";}cout<<"]}\n";
  }
  if(e=="budget_status"){
   cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<timeAsUs(at)<<",\"event\":\"observer_resource_summary\",\"switches\":[";bool comma=false;
   for(const auto&v:coupling_shared_peaks){if(comma)cout<<",";comma=true;cout<<"{\"switch\":\""<<v.first<<"\",\"shared_capacity\":"<<mmu_shared_capacity(v.first)<<",\"shared_peak\":"<<v.second<<",\"shared_final\":"<<mmu_shared_used(v.first)<<",\"pg_peaks\":[";bool inner=false;for(const auto&pg:coupling_pg_peaks[v.first]){if(inner)cout<<",";inner=true;cout<<"{\"ingress\":"<<pg.first<<",\"peak\":"<<pg.second<<"}";}cout<<"]}";}
   cout<<"],\"egress_peaks\":[";comma=false;for(const auto&v:port_peak_bytes){if(comma)cout<<",";comma=true;cout<<"{\"port\":\""<<v.first<<"\",\"peak\":"<<v.second<<"}";}cout<<"]}\n";
  }
 }

 static const set<string> common={"config","resolved_config","host_consume_config","host_consume_rate","summary","budget_status","switch_budget","pg_budget","pause_summary","role_summary","retransmit_breakdown","flow_complete","path","NIC_PFC_RX","PFC_RX","PFC_TX","nic_pfc_xoff","nic_pfc_xon","upstream_pfc_expire","leaf_pfc_expire","switch_mmu_xoff","switch_mmu_xon","switch_mmu_refresh","control_drop","admission_drop","receiver_audit_summary","nic_receiver_summary","trim","header_arrive","rto"};
 bool keep=common.count(e);
 if(e=="packet_hop_tx_start"){
  auto field=[&f](const string&name){string key="\""+name+"\":\"";size_t a=f.find(key);if(a==string::npos)return string();a+=key.size();return f.substr(a,f.find('\"',a)-a);};
  string hop=field("hop"),flow=field("flow");keep=(coupling_observer_mode==1&&(hop.find("leaf7-")==0||hop.find("-leaf7")!=string::npos))||coupling_observed_hops.insert(flow+"|"+hop).second;
 }
 if(coupling_observer_mode==1){
  if(e=="packet_path"||e=="rate_change")keep=true;
  if((e=="mmu_allocate"||e=="mmu_release")&&f.find("\"switch\":\"leaf7\"")!=string::npos)keep=true;
  if((e=="port_enqueue"||e=="tx_start"||e=="tx_end")&&f.find("\"port\":\"leaf7-")!=string::npos)keep=true;
 }
 if(!keep)return;
}if(!cc_trace_emit(e,f))return;if(light_summary&&!light_emit(e))return;if(omit_mmu_samples&&e=="switch_mmu_check")return;if(metrics_only&&e!="trim_execution_config"&&e!="config"&&e!="resolved_config"&&e!="summary"&&e!="pause_summary"&&e!="role_summary"&&e!="retransmit_breakdown"&&e!="jct_summary"&&e!="round_start"&&e!="round_complete"&&e!="job_complete"&&e!="budget_status"&&e!="switch_budget")return;if(compact_trace&&e.compare(0,15,"trim_execution_")!=0&&e!="config"&&e!="resolved_config"&&e!="path"&&e!="packet_path"&&e!="summary"&&e!="pause_summary"&&e!="role_summary"&&e!="retransmit_breakdown"&&e!="jct_summary"&&e!="round_start"&&e!="round_complete"&&e!="job_complete"&&e!="budget_status"&&e!="switch_budget"&&e!="pg_budget"&&e!="switch_mmu_check"&&e!="switch_mmu_xoff"&&e!="switch_mmu_xon"&&e!="switch_mmu_refresh"&&e!="PFC_TX"&&e!="PFC_RX"&&e!="upstream_data_pause"&&e!="upstream_data_resume"&&e!="upstream_pfc_expire"&&e!="nic_consume_pause"&&e!="nic_consume_resume"&&e!="nic_pfc_xoff"&&e!="nic_pfc_xon"&&e!="NIC_PFC_RX"&&e!="GLOBAL_TRIM_GATE_ON"&&e!="GLOBAL_TRIM_GATE_OFF"&&e!="TRIM_FIRST"&&e!="leaf_data_pause"&&e!="leaf_data_resume"&&e!="leaf_pfc_expire"&&e!="flow_complete"&&e!="admission_drop"&&e!="trim"&&e!="header_arrive"&&e!="nack_arrive"&&e!="retransmit"&&e!="retransmit_tx"&&e!="rto"&&e!="rto_check"&&e!="payload_deliver"&&e!="cc_low_start"&&e!="cc_low_end"&&e!="window_block_start"&&e!="window_block_end"&&e!="pacing_send"&&e!="tx_start"&&e!="ack_arrive"&&e!="rate_change"&&e!="mprdma_ack_update"&&e!="reps_mprdma_cc_update"&&e!="reps_data_feedback"&&e!="reps_trim_feedback"&&e!="protocol_path_select"&&e!="send_eligibility_block"&&e!="nic_control_process_enqueue"&&e!="nic_control_process_complete"&&e!="nic_control_process_drop"&&e!="egress_service")return;cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<timeAsUs(at)<<",\"event\":\""<<e<<"\""<<(f.empty()?"":","+f)<<"}\n";}void trace0(const string&e,const string&f=""){trace(ev.now(),e,f);}
 uint64_t special_q(const string&port)const{auto it=switch_queue_bytes.find(port);return it==switch_queue_bytes.end()?0:it->second;}
 string special_snapshot(const string&owner,int ingress){
  uint64_t free=mmu_shared_capacity(owner)-mmu_shared_used(owner),xoff=8192+free/8,I=0;bool any=false;
  auto pgs=switch_pgs.find(owner);if(pgs!=switch_pgs.end())for(auto&item:pgs->second){if(item.first==ingress)I=item.second.bytes;any=any||item.second.xoff;}
  string z="\"shared_free_bytes\":"+to_string(free)+",\"dynamic_xoff_bytes\":"+to_string(xoff)+",\"selected_ingress\":"+to_string(ingress)+",\"selected_ingress_bytes\":"+to_string(I)+",\"selected_margin_bytes\":"+to_string((int64_t)xoff-(int64_t)I)+",\"any_existing_ingress_xoff\":"+(any?"true":"false");
  for(int nic=112;nic<=127;++nic)z+=",\"q"+to_string(nic)+"_bytes\":"+to_string(special_q(owner+"-nic"+to_string(nic)));
  z+=",\"pgs\":[";bool comma=false;if(pgs!=switch_pgs.end())for(auto&item:pgs->second){if(comma)z+=",";comma=true;z+="{\"ingress\":"+to_string(item.first)+",\"bytes\":"+to_string(item.second.bytes)+",\"xoff\":"+(item.second.xoff?"true":"false")+"}";}return z+"]";
 }
 string canonical_port(string n)const{string suffix[] = {"-control","-data"};for(auto&s:suffix)if(n.size()>s.size()&&n.compare(n.size()-s.size(),s.size(),s)==0)return n.substr(0,n.size()-s.size());return n;}
 string switch_owner(const string&port)const{if(port.find("leaf")==0)return port.substr(0,port.find('-'));if(port.find("spine")==0)return port.substr(0,port.find('-'));return "endpoint";}
 uint64_t mmu_total(const string&owner)const{return owner.find("leaf")==0?leaf_total_bytes:spine_total_bytes;}
 uint64_t mmu_ports(const string&owner)const{return owner.find("leaf")==0?leaf_physical_ports:spine_physical_ports;}
 uint64_t mmu_shared_capacity(const string&owner)const{return mmu_total(owner)-256*KiB-mmu_ports(owner)*8*KiB-mmu_ports(owner)*study_headroom_bytes;}
 uint64_t mmu_shared_used(const string&owner)const{uint64_t used=0;auto it=switch_pgs.find(owner);if(it!=switch_pgs.end())for(auto&p:it->second)used+=p.second.shared_used;return used;}
 int64_t current_switch_min_margin(const string&owner)const{uint64_t free_shared=mmu_shared_capacity(owner)-mmu_shared_used(owner),xoff=8*KiB+free_shared/8;int64_t result=(int64_t)xoff;auto it=switch_pgs.find(owner);if(it!=switch_pgs.end())for(auto&item:it->second)result=min(result,(int64_t)xoff-(int64_t)item.second.bytes);return result;}
 pair<string,string>pfc_links(const string&owner,int ingress)const{int id=stoi(owner.substr(owner.find_first_of("0123456789")));if(owner.find("leaf")==0){if(ingress<(int)nics_per_leaf){int nic=id*nics_per_leaf+ingress;return {owner+"-nic"+to_string(nic),"nic"+to_string(nic)+"-"+owner};}int spine=ingress-nics_per_leaf;return {owner+"-spine"+to_string(spine),"spine"+to_string(spine)+"-"+owner};}return {owner+"-leaf"+to_string(ingress),"leaf"+to_string(ingress)+"-"+owner};}
 void send_switch_pfc(const string&owner,int ingress,bool xoff,bool refresh){if(lossy_switch)return;auto path=pfc_links(owner,ingress);LIGHT_TRACE("PFC_TX","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"reverse_port\":\""+path.first+"\",\"xoff\":"+(xoff?"true":"false")+",\"refresh\":"+(refresh?"true":"false"));if(refresh){pfc_refresh_frames++;LIGHT_TRACE("switch_mmu_refresh","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress));}transmit_pfc(path.first,[this,owner,ingress,xoff,refresh,path](){string port=path.second;uint64_t epoch=++port_pfc_epoch[port];bool was=data_port_paused[port];if(xoff&&!was)port_pause_start[port]=ev.now();if(!xoff&&was)port_pause_total[port]+=ev.now()-port_pause_start[port];data_port_paused[port]=xoff;LIGHT_TRACE("PFC_RX","\"origin_switch\":\""+owner+"\",\"origin_ingress\":"+to_string(ingress)+",\"paused_port\":\""+port+"\",\"xoff\":"+(xoff?"true":"false")+",\"refresh\":"+(refresh?"true":"false")+",\"queued_data_bytes\":"+to_string(switch_queue_bytes[port]));LIGHT_TRACE(xoff?"upstream_data_pause":"upstream_data_resume","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"port\":\""+port+"\"");if(!xoff){drain_held(port);return;}schedule(ev.now()+us(8),[this,port,epoch](){if(port_pfc_epoch[port]==epoch&&data_port_paused[port]){port_pause_total[port]+=ev.now()-port_pause_start[port];data_port_paused[port]=false;LIGHT_TRACE("upstream_pfc_expire","\"port\":\""+port+"\",\"queued_data_bytes\":"+to_string(switch_queue_bytes[port]));drain_held(port);}});});if(xoff)schedule(ev.now()+us(4),[this,owner,ingress](){auto it=switch_pgs.find(owner);if(it!=switch_pgs.end()&&it->second[ingress].xoff)send_switch_pfc(owner,ingress,true,true);});}
 void check_switch_mmu(const string&owner){uint64_t free_shared=mmu_shared_capacity(owner)-mmu_shared_used(owner),xoff=8*KiB+free_shared/8,xon=study_xon(xoff,study_hysteresis_bytes);update_trim_ingress(owner);for(auto&item:switch_pgs[owner]){int ingress=item.first;MmuPg&pg=item.second;light_observe_mmu(owner,ingress,pg.bytes,xoff,pg.headroom_used);if(light_summary&&!omit_mmu_samples&&xoff<8192+study_hysteresis_bytes)study_hysteresis_clamps++;min_margin=min(min_margin,(int64_t)xoff-(int64_t)pg.bytes);if(!omit_mmu_samples)LIGHT_TRACE("switch_mmu_check","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"occupancy\":"+to_string(pg.bytes)+",\"xoff\":"+to_string(xoff)+",\"xon\":"+to_string(xon)+",\"shared_free\":"+to_string(free_shared)+",\"headroom_used\":"+to_string(pg.headroom_used));if(!lossy_switch&&pg.bytes>=xoff&&!pg.xoff){pg.xoff=true;pfc_events++;pfc_affected_ports.insert((owner.find("spine")==0?100:0)+ingress);if(!first_fabric_xoff)first_fabric_xoff=ev.now();LIGHT_TRACE("switch_mmu_xoff","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"occupancy\":"+to_string(pg.bytes)+",\"xoff\":"+to_string(xoff));if(owner=="leaf7")LIGHT_TRACE("special_xoff",special_snapshot(owner,ingress));send_switch_pfc(owner,ingress,true,false);}else if(pg.bytes<=xon&&pg.headroom_used==0&&pg.xoff){pg.xoff=false;LIGHT_TRACE("switch_mmu_xon","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"occupancy\":"+to_string(pg.bytes)+",\"xon\":"+to_string(xon));send_switch_pfc(owner,ingress,false,false);}}}
 map<string,map<int,pretrim::EgressPoolLabels>> tail_pool_labels;
 bool tail_enabled() const { return trim_threshold_policy==pretrim::TrimThresholdPolicy::Tail; }
 uint64_t tail_egress_shared(const string& owner,const string& port) const {
  auto sw=tail_pool_labels.find(owner);
  uint64_t shared=0;
  if(sw!=tail_pool_labels.end())for(const auto& pg:sw->second)shared+=pg.second.shared(port);
  return shared;
 }
 void account_switch_release(const string&owner,int ingress,uint32_t memory){
  MmuPg&pg=switch_pgs[owner][ingress];
  assert(pg.bytes==pg.reserve_used+pg.shared_used+pg.headroom_used);
  assert(memory<=pg.bytes && memory<=switch_mmu_bytes[owner]);
  // Pool occupancy is aggregate PG accounting, not packet ownership. Any
  // departure from this PG releases Headroom first, then Shared and Reserve.
  // Using the frame's original labels would pin Headroom to the FIFO tail and
  // delay XON until that tail drains even when occupancy is already below XON.
  uint32_t headroom=min<uint64_t>(memory,pg.headroom_used);
  uint32_t shared=min<uint64_t>(memory-headroom,pg.shared_used);
  uint32_t reserve=memory-headroom-shared;
  assert(reserve<=pg.reserve_used);
  switch_mmu_bytes[owner]-=memory;pg.bytes-=memory;
  pg.headroom_used-=headroom;pg.shared_used-=shared;pg.reserve_used-=reserve;
  LIGHT_TRACE("mmu_release","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"bytes\":"+to_string(memory)+",\"reserve\":"+to_string(reserve)+",\"shared\":"+to_string(shared)+",\"headroom\":"+to_string(headroom));
  check_switch_mmu(owner);
 }
 bool account_switch_enqueue(const string&port,const string&owner,int ingress,uint32_t memory,uint32_t&reserve,uint32_t&shared,uint32_t&headroom){
  uint64_t control=control_queued[owner],target=owner=="leaf3"?physical-control_bytes:0,used=switch_mmu_bytes[owner]+control+target;if(used+memory>mmu_total(owner)){admission_drops++;LIGHT_TRACE("admission_drop","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"reason\":\"total\",\"used\":"+to_string(used)+",\"request\":"+to_string(memory)+",\"capacity\":"+to_string(mmu_total(owner)));return false;}
  MmuPg&pg=switch_pgs[owner][ingress];uint32_t left=memory;reserve=min<uint64_t>(left,8*KiB-pg.reserve_used);left-=reserve;if(pg.xoff){uint64_t available=study_headroom_bytes-pg.headroom_used;if(left>available){headroom_violations++;LIGHT_TRACE("headroom_violation","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"headroom_used\":"+to_string(pg.headroom_used)+",\"request\":"+to_string(left)+",\"available\":"+to_string(available)+",\"xoff\":true");admission_drops++;return false;}headroom=left;if(headroom){headroom_allocations++;LIGHT_TRACE("headroom_allocate","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"bytes\":"+to_string(headroom)+",\"headroom_used_before\":"+to_string(pg.headroom_used));}left=0;}else{shared=min<uint64_t>(left,mmu_shared_capacity(owner)-mmu_shared_used(owner));left-=shared;if(left){admission_drops++;LIGHT_TRACE("admission_drop","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"reason\":\"shared_exhausted_before_xoff\",\"request\":"+to_string(left));return false;}}
  if(tail_enabled())tail_pool_labels[owner][ingress].enqueue(port,reserve,shared,headroom);
  if(port.find("-nic")!=string::npos)++ports[port].resident_pgs[ingress];pg.bytes+=memory;pg.reserve_used+=reserve;pg.shared_used+=shared;pg.headroom_used+=headroom;pg.headroom_peak=max(pg.headroom_peak,pg.headroom_used);max_pg_headroom_used=max(max_pg_headroom_used,pg.headroom_used);switch_mmu_bytes[owner]+=memory;switch_mmu_peak[owner]=max(switch_mmu_peak[owner],switch_mmu_bytes[owner]+control+target);LIGHT_TRACE("mmu_allocate","\"switch\":\""+owner+"\",\"ingress\":"+to_string(ingress)+",\"bytes\":"+to_string(memory)+",\"reserve\":"+to_string(reserve)+",\"shared\":"+to_string(shared)+",\"headroom\":"+to_string(headroom)+",\"headroom_used\":"+to_string(pg.headroom_used)+",\"headroom_remaining\":"+to_string(study_headroom_bytes-pg.headroom_used));check_switch_mmu(owner);return true;
 }
 void try_service(const string&port){
  PortState&state=ports[port];if(state.busy||link_down[port])return;
  while(!state.data.empty()&&state.data.front().still_needed&&!state.data.front().still_needed()){mlx_pacing_source_done(state.data.front().source_packet);state.data.pop_front();queued_frames--;retransmit_cancelled++;LIGHT_TRACE("unordered_source_retx_cancel","\"port\":\""+port+"\",\"stage\":\"before_tx_start\"");}
  QueuedFrame frame;bool have=false;
  if(!state.mac_control.empty()){
   frame=move(state.mac_control.front());state.mac_control.pop_front();have=true;
  }else if(!state.control.empty()){frame=move(state.control.front());state.control.pop_front();have=true;}
  else if(!data_port_paused[port]&&!state.data.empty()){
   if(pretrim_fc_enabled&&port.find("nic")==0){
    auto it=state.data.begin();
    while(it!=state.data.end()){
     if(it->still_needed&&!it->still_needed()){mlx_pacing_source_done(it->source_packet);it=state.data.erase(it);queued_frames--;retransmit_cancelled++;continue;}
     if(fc_packet_allowed(it->source_packet))break;
     ++it;
    }
    if(it==state.data.end())return;
    // Keep other-destination NIC traffic runnable while one destination is gated.
    if(it!=state.data.begin()){QueuedFrame chosen=move(*it);state.data.erase(it);state.data.push_front(move(chosen));}
   }
   const QueuedFrame&head=state.data.front();
   if(head.pacing_flow>=0){
    FlowState&f=flows[head.pacing_flow];double live_rate=qp_cc(head.pacing_flow)=="dcqcn"?min(f.base_rate,f.current_rate):f.base_rate;
    simtime_picosec due=pretrim::live_pacing_eligible_ps(nic_last_data_tx[head.pacing_flow],ev.now(),live_rate,nic_last_data_wire.count(head.pacing_flow)?nic_last_data_wire.at(head.pacing_flow):head.wire);
    if(due>ev.now()){
     if(!state.pacing_wake_pending||state.pacing_wake_at!=due){
      state.pacing_wake_pending=true;state.pacing_wake_at=due;uint64_t epoch=++state.pacing_wake_epoch;
      LIGHT_TRACE("nic_pacing_wait","\"flow\":\""+f.name+"\",\"port\":\""+port+"\",\"rate_gbps\":"+to_string(live_rate)+",\"eligible_us\":"+to_string(timeAsUs(due)));
      schedule(due,[this,port,epoch](){PortState&state=ports[port];if(state.pacing_wake_epoch!=epoch)return;state.pacing_wake_pending=false;try_service(port);});
     }
     return;
    }
   }
   frame=move(state.data.front());state.data.pop_front();have=true;
  }
  if(!have)return;
  state.pacing_wake_pending=false;++state.pacing_wake_epoch;
  if(!frame.control&&frame.pacing_flow>=0){nic_last_data_tx[frame.pacing_flow]=ev.now();nic_last_data_wire[frame.pacing_flow]=frame.wire;}
  if(state.busy){serializer_overlap_violations++;return;}if(!frame.control&&data_port_paused[port]){paused_tx_start_violations++;state.data.push_front(move(frame));return;}
  state.busy=true;queued_frames--;inflight_frames++;simtime_picosec duration=serialization(frame.wire);state.tx_end=ev.now()+duration;LIGHT_TRACE("tx_start","\"port\":\""+port+"\",\"priority\":\""+(frame.control?"control":"data")+"\",\"wire_bytes\":"+to_string(frame.wire)+",\"trimmed_header\":"+(frame.trimmed_header?"true":"false")+",\"tx_end_us\":"+to_string(timeAsUs(state.tx_end)));
  if(frame.control&&!frame.mac_control)control_queued[frame.control_pool]-=frame.memory;if(frame.mmu_accounted){if(port.find("-nic")!=string::npos){
   auto& resident=state.resident_pgs;auto it=resident.find(frame.ingress);
   if(it==resident.end()||!it->second)throw logic_error("missing resident ingress PG");
   if(--it->second==0)resident.erase(it);
  }
   switch_queue_bytes[port]-=frame.memory;
   if(tail_enabled()){
    const auto& pg=switch_pgs.at(frame.owner).at(frame.ingress);
    const MmuPg before=pg;
    account_switch_release(frame.owner,frame.ingress,frame.memory);
    tail_pool_labels.at(frame.owner).at(frame.ingress).release(port,
     before.reserve_used-pg.reserve_used,before.shared_used-pg.shared_used,before.headroom_used-pg.headroom_used);
   }else account_switch_release(frame.owner,frame.ingress,frame.memory);
  }if(frame.on_start)frame.on_start();
  uint64_t tx_generation=link_failure_generation[port];
  schedule(state.tx_end,[this,port,frame,tx_generation](){PortState&state=ports[port];LIGHT_TRACE("tx_end","\"port\":\""+port+"\",\"priority\":\""+(frame.control?"control":"data")+"\",\"wire_bytes\":"+to_string(frame.wire));state.busy=false;inflight_frames--;schedule(ev.now()+PROP,[this,frame,tx_generation](){if(link_down[frame.port]||link_failure_generation[frame.port]!=tx_generation){LIGHT_TRACE("link_inflight_drop","\"port\":\""+frame.port+"\",\"priority\":\""+(frame.control?"control":"data")+"\",\"wire_bytes\":"+to_string(frame.wire));return;}LIGHT_TRACE("arrival","\"port\":\""+frame.port+"\",\"priority\":\""+(frame.control?"control":"data")+"\",\"wire_bytes\":"+to_string(frame.wire));frame.arrival();});try_service(port);});
 }
 void transmit_pfc(const string& port,function<void()> arrival){
  QueuedFrame frame{};
  frame.port=port;
  frame.wire=frame.memory=64;
  frame.ingress=-1;
  frame.control=frame.mac_control=true;
  frame.arrival=move(arrival);
  auto& pending=ports[port].mac_control;
  if(!pending.empty()){pending.back()=move(frame);return;}
  pending.push_back(move(frame));
  ++queued_frames;
  LIGHT_TRACE("port_enqueue","\"port\":\""+port+"\",\"priority\":\"control\",\"wire_bytes\":64,\"trimmed_header\":false,\"memory_bytes\":64");
  try_service(port);
 }
 void transmit(const string&n,uint32_t b,function<void()>a,int ingress=-1,uint32_t memory=0,bool admitted=false,function<void()>on_start=function<void()>(),int pacing_flow=-1,function<bool()>still_needed=function<bool()>(),shared_ptr<SimPacket>source_packet=nullptr,bool trimmed_header=false){
  bool control=n.find("control")!=string::npos||n.find("feedback")!=string::npos||n.find("-ack")!=string::npos;string port=canonical_port(n),owner=switch_owner(port),control_pool=owner=="endpoint"?port:owner;uint32_t stored=memory?memory:b;QueuedFrame frame;frame.name=n;frame.port=port;frame.owner=owner;frame.control_pool=control_pool;frame.wire=b;frame.memory=stored;frame.ingress=ingress;frame.control=control;frame.trimmed_header=trimmed_header;frame.mmu_accounted=false;frame.arrival=a;frame.on_start=on_start;frame.pacing_flow=pacing_flow;frame.still_needed=still_needed;frame.source_packet=source_packet;
  if(control){if(control_queued[control_pool]+stored>256*KiB){control_drops++;LIGHT_TRACE("control_drop","\"link\":\""+port+"\"");return;}control_queued[control_pool]+=stored;control_peak=max(control_peak,control_queued[control_pool]);ports[port].control.push_back(frame);}else{if(owner!="endpoint"){if(!account_switch_enqueue(port,owner,ingress,stored,frame.reserve,frame.shared,frame.headroom))return;frame.mmu_accounted=true;switch_queue_bytes[port]+=stored;port_peak_bytes[port]=max(port_peak_bytes[port],switch_queue_bytes[port]);max_switch_queue=max(max_switch_queue,switch_queue_bytes[port]);}ports[port].data.push_back(frame);}queued_frames++;LIGHT_TRACE("port_enqueue","\"port\":\""+port+"\",\"priority\":\""+(control?"control":"data")+"\",\"wire_bytes\":"+to_string(b)+",\"trimmed_header\":"+(trimmed_header?"true":"false")+",\"memory_bytes\":"+to_string(stored));try_service(port);
 }
 void drain_held(const string&port){try_service(port);}
 void refresh_nic_pacing(FlowState&f){try_service("nic"+to_string(f.src)+"-leaf"+to_string(leaf_of_nic(f.src)));int id=&f-&flows[0];if(dcqcn_states.count(id)&&mlx_pacing_mode(id))mlx_pacing_pump(id);}
 void add_flow(string n,FlowRole role,int s,int d,int p,uint64_t c,simtime_picosec st,double rate=0,uint64_t total_bytes=0,double initial_gbps=0,int qp_key=-1){if(!total_bytes)total_bytes=c*4096;flows.push_back(FlowState(n,role,s,d,leaf_of_nic(s)==leaf_of_nic(d)?-1:p,pretrim::packet_count(total_bytes),st,rate));int id=flows.size()-1;
  if(leaf_of_nic(s)!=leaf_of_nic(d)){
   // The QP key substitutes for transport ports in this packet model.
   uint32_t endpoints=pretrim::ops_freebsd_hash(d,s,seed);
   flows[id].feedback_spine=pretrim::ops_freebsd_hash(endpoints,qp_key<0?id:qp_key,leaf_of_nic(d))%spine_count;
  }
  flows[id].total_payload_bytes=total_bytes;flows[id].qp_config=pretrim::hybrid_stage_b_dispatch(hybrid_qp_enabled,flow_role_name(role),protocol,lb,cc,unordered_enabled);if(flows[id].qp_config.lb=="ecmp"){flows[id].qp_config.protocol="dcqcn";flows[id].qp_config.cc="dcqcn";}artifact_init(id);dcqcn_reps_init(id);if(common_cc(id))common_cc_states[id].reset(new pretrim::CommonNackCc(50,PAYLOAD));if(unordered_enabled&&qp_protocol(id)=="reps")unordered_reps_cc[id].reset(new pretrim::UecDctcpState(50,16384));rx_windows[id].reset(new pretrim::TransportRxWindow(rx_window_psn,rx_metadata_budget.for_nic(d),unordered_enabled));if(unordered_enabled||((qp_protocol(id)=="glb"||qp_protocol(id)=="reps")&&reliable_transport=="finite_rx_selective_v1"))finite_rx_recovery[id].reset(new pretrim::FiniteRxRecovery(rx_window_psn));if(qp_protocol(id)=="mprdma"||qp_protocol(id)=="reps")mprdma_states[id].reset(new pretrim::MpRdmaState(128.0,8,32));if(qp_protocol(id)=="reps")reps_states[id].reset(new pretrim::RepsState(8,8,mix64(seed^(uint64_t)id),reps_trim_freezing_extension));else if(qp_protocol(id)=="glb")glb_states[id].reset(new pretrim::GlbApproxState(8,4));if(!artifact_qp(id)&&(qp_protocol(id)=="glb"||qp_protocol(id)=="dcqcn")){if(dcqcn_model=="mlx"||dcqcn_model=="nvidia-barre"){auto qp_config=dcqcn_mlx_config;if(initial_gbps>0)qp_config.initial_gbps=initial_gbps;dcqcn_mlx_states[id].reset(new pretrim::DcqcnMlxState(flows[id].base_rate,qp_config));flows[id].current_rate=flows[id].target_rate=dcqcn_mlx_states[id]->rate();}else dcqcn_states[id].reset(new pretrim::DcqcnState(flows[id].base_rate,1.0/256.0,legacy_profile().ai,legacy_profile().hai,legacy_profile().fast_cycles,10*MiB,dcqcn_model!="legacy"));}LIGHT_TRACE("hybrid_qp_config","\"flow\":\""+n+"\",\"role\":\""+flow_role_name(role)+"\",\"protocol\":\""+qp_protocol(id)+"\",\"lb\":\""+qp_lb(id)+"\",\"cc\":\""+qp_cc(id)+"\",\"hybrid\":"+(hybrid_qp_enabled?"true":"false")+",\"src\":"+to_string(s)+",\"dst\":"+to_string(d));}
 void mark_trim_induced_ce(shared_ptr<SimPacket>p,const string&owner,bool effective_gate){
  p->native_ce=p->ecn;
  if(pretrim::trim_induced_ce_allowed(trim_induced_ce,!p->header,effective_gate,p->ecn_capable)){
   p->ecn=true;p->induced_ce=true;
   LIGHT_TRACE("trim_induced_ce","\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"flow\":\""+flows[p->flow].name+"\",\"switch\":\""+owner+"\",\"native_ce\":"+(p->native_ce?"true":"false"));
  }
 }
 void note_trim(shared_ptr<SimPacket>p){event_record_trim(p);string role=flow_role_name(flows[p->flow].role);trim_count++;role_trim[role]++;if(!unique_trimmed.insert(p->psn).second)role_duplicate_trim[role]++;}
function<void()> packet_hop_start(shared_ptr<SimPacket>p,const string&hop,simtime_picosec enqueued){return [this,p,hop,enqueued](){fc_observe_hop(p,hop);light_observe_hop(p,hop,enqueued);LIGHT_TRACE("packet_hop_tx_start","\"attempt\":"+to_string(p->attempt)+",\"psn\":"+to_string(p->psn)+",\"flow\":\""+flows[p->flow].name+"\",\"flow_role\":\""+flow_role_name(flows[p->flow].role)+"\",\"hop\":\""+hop+"\",\"queue_wait_us\":"+to_string(timeAsUs(ev.now()-enqueued))+",\"pfc_paused\":"+(data_port_paused[canonical_port(hop)]?"true":"false"));string first="nic"+to_string(p->src)+"-leaf"+to_string(leaf_of_nic(p->src));if(hop==first){fc_source_tx(p);LIGHT_TRACE("source_packet_tx","\"flow\":\""+flows[p->flow].name+"\",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"reservation_id\":"+to_string(p->pacing_reservation_id)+",\"reserved_at_us\":"+to_string(p->pacing_reserved_us)+",\"reserved_rate_gbps\":"+to_string(p->pacing_reserved_rate)+",\"current_rate_gbps\":"+to_string(flows[p->flow].current_rate)+",\"retransmit\":"+(p->retransmit?"true":"false"));if(probe_psns.count(p->psn)&&probe_tx_seen.insert(p->psn).second)probe_tx_start++;if(!packet_first_tx.count(p->psn))packet_first_tx[p->psn]=ev.now();arm_rto(p);nvidia_source_tx(p);mlx_pacing_source_done(p);}};}
 void start_jct_round(){int h[]={0,1,2,3,8,9,10,11,16,17,18,19,24,25,26,27};jct_round_start=ev.now();if(jct_round==0)jct_start=ev.now();size_t begin=flows.size();if(scenario=="jct_permutation"){for(int a=0;a<16;a++){int b=(a+5)%16;add_flow("round-"+to_string(jct_round)+"-healthy-"+to_string(h[a])+"-"+to_string(h[b]),ROLE_HEALTHY,h[a],h[b],ecmp(h[a],h[b]),64,ev.now());}}else{for(int a=0;a<16;a++)for(int b=0;b<16;b++)if(a!=b)add_flow("round-"+to_string(jct_round)+"-healthy-"+to_string(h[a])+"-"+to_string(h[b]),ROLE_HEALTHY,h[a],h[b],ecmp(h[a],h[b]),64,ev.now());}jct_round_pending=flows.size()-begin;LIGHT_TRACE("round_start","\"round\":"+to_string(jct_round)+",\"flows\":"+to_string(jct_round_pending));for(size_t i=begin;i<flows.size();i++){FlowState*f=&flows[i];LIGHT_TRACE("path","\"flow\":\""+f->name+"\",\"flow_role\":\""+flow_role_name(f->role)+"\",\"src\":"+to_string(f->src)+",\"dst\":"+to_string(f->dst)+",\"spine\":"+to_string(f->spine));schedule(ev.now(),[this,f](){send_next(f,0);});}}
 void jct_flow_complete(const FlowState&f){if(!jct_mode||f.name.find("round-")!=0)return;if(--jct_round_pending)return;double cct=timeAsUs(ev.now()-jct_round_start);round_cct_us.push_back(cct);LIGHT_TRACE("round_complete","\"round\":"+to_string(jct_round)+",\"cct_us\":"+to_string(cct));if(++jct_round<20)schedule(ev.now()+us(50),[this](){start_jct_round();});else{jct_finish=ev.now();LIGHT_TRACE("job_complete","\"jct_us\":"+to_string(timeAsUs(jct_finish-jct_start)));}}
 void emit_inventory(){for(uint32_t n=0;n<nic_count;n++){int l=leaf_of_nic(n);string a="nic"+to_string(n)+"-leaf"+to_string(l),b="leaf"+to_string(l)+"-nic"+to_string(n);LIGHT_TRACE("link_inventory","\"link\":\""+a+"\",\"serializer\":\""+a+"\",\"queue\":\""+a+":data/control\",\"mmu\":\"endpoint\"");LIGHT_TRACE("link_inventory","\"link\":\""+b+"\",\"serializer\":\""+b+"\",\"queue\":\""+b+":data/control\",\"mmu\":\"leaf"+to_string(l)+"\"");}for(uint32_t l=0;l<leaf_count;l++)for(uint32_t s=0;s<spine_count;s++){string a="leaf"+to_string(l)+"-spine"+to_string(s),b="spine"+to_string(s)+"-leaf"+to_string(l);LIGHT_TRACE("link_inventory","\"link\":\""+a+"\",\"serializer\":\""+a+"\",\"queue\":\""+a+":data/control\",\"mmu\":\"leaf"+to_string(l)+"\"");LIGHT_TRACE("link_inventory","\"link\":\""+b+"\",\"serializer\":\""+b+"\",\"queue\":\""+b+":data/control\",\"mmu\":\"spine"+to_string(s)+"\"");}}
 int route_usable(int candidate){if(!notified_bad_spines.count(candidate)){if(previously_notified_spines.count(candidate))LIGHT_TRACE("route_reuse","\"path\":"+to_string(candidate));return candidate;}for(int offset=1;offset<8;offset++){int alternative=(candidate+offset)%8;if(!notified_bad_spines.count(alternative)){LIGHT_TRACE("route_avoidance","\"requested_path\":"+to_string(candidate)+",\"selected_path\":"+to_string(alternative)+",\"knowledge\":\"delayed_link_notification\"");return alternative;}}return candidate;}
 map<int,unique_ptr<pretrim::OpsRandomEntropy>> ops_entropy_states;
 int ops_random_path(FlowState*f,uint64_t seq,bool retransmission){
  int id=int(f-&flows[0]);auto&state=ops_entropy_states[id];
  if(!state){state.reset(new pretrim::OpsRandomEntropy(seed,id,f->src,f->dst));
   LIGHT_TRACE("ops_config","\"flow\":\""+f->name+"\",\"entropy_values\":65535,\"entropy_max\":65534,\"upstream_mode\":\"OBLIVIOUS\",\"rng\":\"per_qp_splitmix64_independent\"");}
  auto choice=state->next();
  LIGHT_TRACE("ops_entropy_select","\"flow\":\""+f->name+"\",\"seq\":"+to_string(seq)+",\"entropy\":"+to_string(choice.entropy)+",\"hash_salt\":"+to_string(state->salt())+",\"path\":"+to_string(choice.path)+",\"retransmit\":"+(retransmission?"true":"false"));
  return choice.path;
 }
 int choose_protocol_path(FlowState*f,uint64_t seq,bool retransmission,string&source){
  if(leaf_of_nic(f->src)==leaf_of_nic(f->dst)){source="local_leaf";return -1;}
  int id=f-&flows[0];
  if(qp_lb(id)=="fixed"){source="fixed";return 0;}
  if(dcqcn_reps(id))return dcqcn_reps_select(f,source);
  if(artifact_qp(id)&&(qp_protocol(id)=="mprdma"||qp_protocol(id)=="reps"))return artifact_select(f,seq,retransmission,source);
  if(hybrid_qp_enabled&&qp_lb(id)=="ops"){source="ops";return ops_random_path(f,seq,retransmission);}
  if(hybrid_qp_enabled&&f->role==ROLE_BACKGROUND){source="ecmp";return f->spine;}
  if(qp_protocol(id)=="mprdma"){
   probe_check_events++;
   uint32_t path=0;
   if(!retransmission&&mprdma_states[id]->consume_credit(path)){
    probe_credit_eligible++;
    if(ev.now()>=f->next_probe){
     f->next_probe=ev.now()+timeFromUs(f->srtt_us);
     probe_random_samples++;
     uint64_t draw=mix64(0x6a09e667f3bcc909ULL^(uint64_t)(uint32_t)seed^((uint64_t)id<<32)^f->probe_round++);
     double sample=(double)(draw>>11)*(1.0/9007199254740992.0);
     if(sample<mprdma_probe_probability){probe_sample_successes++;probe_psns.insert(next_psn-1);uint32_t old=path;path=(uint32_t)(mix64(draw^0xbb67ae8584caa73bULL)%8);source="periodic_probe";LIGHT_TRACE("mprdma_path_probe","\"flow\":\""+f->name+"\",\"seq\":"+to_string(seq)+",\"ack_path\":"+to_string(old)+",\"probe_path\":"+to_string(path)+",\"sample\":"+to_string(sample)+",\"probability\":"+to_string(mprdma_probe_probability)+",\"srtt_us\":"+to_string(f->srtt_us)+",\"path_was_pruned\":"+(mprdma_states[id]->path_pruned(path)?"true":"false"));return route_usable(path);}
    }else probe_rtt_filtered++;
    source="ack_clock";return route_usable(path);
   }
   source=retransmission?"feedback_retransmission":"initial_window";return route_usable(mix64((uint64_t)seed^seq^((uint64_t)id<<32))%8);
  }
  if(qp_protocol(id)=="reps"){uint32_t ignored=0;if(!unordered_enabled&&!retransmission&&seq>=128)mprdma_states[id]->consume_credit(ignored);uint64_t reused_before=reps_states[id]->cache_reuse_selections();bool was_frozen=reps_states[id]->freezing();
uint32_t path=reps_states[id]->select_path_at(8,(uint64_t)timeAsUs(ev.now()));
LIGHT_TRACE("reps_route_decision","\"flow\":\""+f->name+"\",\"seq\":"+to_string(seq)+",\"retransmit\":"+(retransmission?"true":"false")+",\"path\":"+to_string(path)+",\"was_frozen\":"+(was_frozen?"true":"false")+",\"is_frozen\":"+(reps_states[id]->freezing()?"true":"false")+",\"retained_entropies\":"+to_string(reps_states[id]->retained_entropies())+",\"frozen_reuse_total\":"+to_string(reps_states[id]->frozen_cache_reuse_selections())+",\"freeze_exits\":"+to_string(reps_states[id]->freeze_exits())+",\"random_exploration_total\":"+to_string(reps_states[id]->random_exploration_selections()));source=retransmission?"reps_feedback_retransmission":(reps_states[id]->cache_reuse_selections()>reused_before?"reps_cached_entropy":"reps_random_exploration");return route_usable(path);}if(qp_protocol(id)=="glb"){source="delayed_glb_profile";return route_usable(glb_states[id]->select((uint64_t)timeAsUs(ev.now())));}source=(qp_lb(id)=="ops"||(qp_lb(id)=="hybrid"&&f->role==ROLE_HEALTHY))?"ops":"ecmp";return route_usable(source=="ops"?ops_random_path(f,seq,retransmission):f->spine);
 }
 void send_next(FlowState*f,uint64_t){if(f->next_packet>=f->packets)return;if(!fc_new_allowed(int(f-&flows[0])))return;int id=f-&flows[0];if(mlx_pacing_mode(id)&&mlx_pacing_busy(id))return;if(unordered_enabled&&!unordered_sender_ready(f))return;const uint32_t next_payload=pretrim::packet_payload(f->total_payload_bytes,f->next_packet);
 if(artifact_qp(id)&&(f->outstanding_bytes+next_payload+((reps_mprdma_window_profile||artifact_cc_name=="nscc")?HEADER_WIRE*(f->outstanding_psns.size()+1):0))>artifact_cc_window(id)){LIGHT_TRACE("artifact_cwnd_block","\"flow\":\""+f->name+"\",\"cwnd_bytes\":"+to_string(artifact_cc_window(id))+",\"outstanding_bytes\":"+to_string(f->outstanding_bytes));return;}
 if(common_cc(id)&&f->outstanding_bytes+next_payload>common_cc_states[id]->window_bytes()){
 LIGHT_TRACE("common_cwnd_block","\"flow\":\""+f->name+"\",\"outstanding_bytes\":"+to_string(f->outstanding_bytes)+",\"cwnd_bytes\":"+to_string(common_cc_states[id]->window_bytes()));return;}
 if(common_cc(id)&&qp_protocol(id)=="mprdma")mprdma_states[id]->use_external_cwnd(common_cc_states[id]->cwnd());if(!artifact_qp(id)&&(qp_protocol(id)=="mprdma"||(!unordered_enabled&&qp_protocol(id)=="reps"))&&mprdma_states[id]->recovery_active()){LIGHT_TRACE("send_eligibility_block","\"flow\":\""+f->name+"\",\"reason\":\"recovery\",\"next_seq\":"+to_string(f->next_packet));return;}if(!artifact_qp(id)&&(qp_protocol(id)=="mprdma"||(!unordered_enabled&&qp_protocol(id)=="reps"))&&leaf_of_nic(f->src)!=leaf_of_nic(f->dst)&&f->next_packet>=128&&!mprdma_states[id]->has_credit()){LIGHT_TRACE("send_eligibility_block","\"flow\":\""+f->name+"\",\"reason\":\"ack_credit\",\"next_seq\":"+to_string(f->next_packet));return;}uint64_t send_window=pretrim::sender_cap_bytes(diagnostic_sender_window_psn,PAYLOAD);if(qp_protocol(id)=="reps"&&!common_cc(id)&&!artifact_qp(id))send_window=min<uint64_t>(send_window,(uint64_t)floor(unordered_enabled?unordered_reps_cc[id]->cwnd():mprdma_states[id]->cwnd())*PAYLOAD);if(f->outstanding_bytes+next_payload>send_window){window_block_events++;if(!f->window_blocked){f->window_blocked=true;f->window_block_start=ev.now();LIGHT_TRACE("window_block_start","\"flow\":\""+f->name+"\"");}LIGHT_TRACE("window_block","\"flow\":\""+f->name+"\",\"outstanding_bytes\":"+to_string(f->outstanding_bytes)+",\"send_window_bytes\":"+to_string(send_window));return;}if(qp_protocol(id)=="mprdma"&&!artifact_qp(id)){
 auto&native=*mprdma_states[id];
 string state="\"flow\":\""+f->name+"\",\"next_seq\":"+to_string(f->next_packet)+",\"available_window_packets\":"+to_string(native.available_window())+",\"cwnd_packets\":"+to_string(native.cwnd())+",\"snd_nxt\":"+to_string(native.snd_nxt())+",\"snd_una\":"+to_string(native.snd_una())+",\"inflate\":"+to_string(native.inflate())+",\"ack_credit\":"+to_string(native.ack_credit())+",\"outstanding_packets\":"+to_string(f->outstanding_psns.size());
 if(!native.new_data_allowed(f->outstanding_psns.size(),pretrim::sender_cap_packets(diagnostic_sender_window_psn),leaf_of_nic(f->src)!=leaf_of_nic(f->dst))){LIGHT_TRACE("mp_available_window_block",state);return;}
 LIGHT_TRACE("mp_new_send_grant",state);
}auto p=make_shared<SimPacket>();p->psn=next_psn++;p->seq=f->next_packet;p->payload=next_payload;p->memory=p->wire=p->payload+HEADER_WIRE;p->flow=id;p->src=f->src;p->dst=f->dst;string source;p->spine=choose_protocol_path(f,p->seq,false,source);if(p->spine>=0&&(artifact_qp(id)||dcqcn_reps(id)))p->entropy=artifact_last_entropy[id];p->ingress=local_to_leaf(*p)?nic_offset(p->src):p->spine;LIGHT_TRACE("protocol_path_select","\"flow\":\""+f->name+"\",\"psn\":"+to_string(p->psn)+",\"path\":"+to_string(p->spine)+",\"source\":\""+source+"\"");f->next_packet++;f->outstanding_psns.insert(p->psn);f->outstanding_bytes+=p->payload;f->max_outstanding_bytes=max(f->max_outstanding_bytes,f->outstanding_bytes);offered+=p->payload;if(unordered_enabled)unordered_descriptor_peak=max(unordered_descriptor_peak,unordered_nic_outstanding(f->src));if(qp_protocol(id)=="mprdma"||(!unordered_enabled&&qp_protocol(id)=="reps"))mprdma_states[id]->note_sent(p->seq);original_packets[make_pair(id,p->seq)]=make_shared<SimPacket>(*p);LIGHT_TRACE("packet_path","\"psn\":"+to_string(p->psn)+",\"flow\":\""+f->name+"\",\"flow_role\":\""+flow_role_name(f->role)+"\",\"spine\":"+to_string(p->spine));LIGHT_TRACE("packet_send","\"psn\":"+to_string(p->psn)+",\"flow\":\""+f->name+"\",\"outstanding_bytes\":"+to_string(f->outstanding_bytes));fc_reserve_new(p);paced_send(p,false,0);}
bool pacing_deliver(shared_ptr<SimPacket>p,bool retransmission,uint64_t generation){FlowState&f=flows[p->flow];LIGHT_TRACE("pacing_dequeue","\"reservation_id\":"+to_string(p->pacing_reservation_id)+",\"flow\":\""+f.name+"\",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt));if(retransmission&&(!f.outstanding_psns.count(p->psn)||!retrans_pending.count(p->psn)||retrans_epoch[p->psn]!=generation)){retransmit_cancelled++;LIGHT_TRACE("retransmit_cancelled","\"psn\":"+to_string(p->psn));return false;}if(retransmission){retrans_pending.erase(p->psn);retrans_inflight.insert(p->psn);retransmit_bytes+=p->payload;retransmit_cause_bytes[make_pair(flow_role_name(f.role),p->feedback_reason)]+=p->payload;retransmit_cause_packets[make_pair(flow_role_name(f.role),p->feedback_reason)]++;LIGHT_TRACE("retransmit_tx","\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"flow\":\""+f.name+"\",\"flow_role\":\""+flow_role_name(f.role)+"\",\"direct_reason\":\""+p->feedback_reason+"\"");}double actual=qp_cc(p->flow)=="dcqcn"?min(f.base_rate,f.current_rate):f.base_rate;double interval=f.last_send?timeAsUs(ev.now()-f.last_send):0;f.last_send=ev.now();LIGHT_TRACE("pacing_send","\"flow\":\""+f.name+"\",\"psn\":"+to_string(p->psn)+",\"retransmit\":"+(retransmission?"true":"false")+",\"application_limit_gbps\":"+to_string(f.base_rate)+",\"cc_current_gbps\":"+to_string(f.current_rate)+",\"cc_target_gbps\":"+to_string(f.target_rate)+",\"actual_pacing_gbps\":"+to_string(actual)+",\"outstanding_bytes\":"+to_string(f.outstanding_bytes)+",\"inter_send_us\":"+to_string(interval));route_to_leaf(p);return true;}
void paced_send(shared_ptr<SimPacket>p,bool retransmission,uint64_t generation){if(mlx_pacing_mode(p->flow)){mlx_pacing_enqueue(p,retransmission,generation);return;}FlowState&f=flows[p->flow];simtime_picosec start=max(ev.now(),f.next_pace);double rate=qp_cc(p->flow)=="dcqcn"?min(f.base_rate,f.current_rate):f.base_rate;p->pacing_reservation_id=++pacing_reservation_serial;p->pacing_reserved_rate=rate;p->pacing_reserved_us=timeAsUs(ev.now());LIGHT_TRACE("pacing_reserve","\"flow\":\""+f.name+"\",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"reservation_id\":"+to_string(p->pacing_reservation_id)+",\"start_us\":"+to_string(timeAsUs(start))+",\"rate_gbps\":"+to_string(rate)+",\"wire_bytes\":"+to_string(p->wire));f.next_pace=start+(simtime_picosec)(p->wire*8e3/rate);schedule(start,[this,p,retransmission,generation,&f](){pacing_deliver(p,retransmission,generation);});schedule(f.next_pace,[this,&f](){send_next(&f,0);});}

 bool lossy_full_fits(const string&owner,int ingress,uint32_t memory)const{
  uint64_t reserve_used=0;auto sw=switch_pgs.find(owner);
  if(sw!=switch_pgs.end()){auto pg=sw->second.find(ingress);if(pg!=sw->second.end())reserve_used=pg->second.reserve_used;}
  uint64_t reserve=min<uint64_t>(memory,8*KiB-reserve_used);
  uint64_t control=0,data=0;auto c=control_queued.find(owner);if(c!=control_queued.end())control=c->second;
  auto d=switch_mmu_bytes.find(owner);if(d!=switch_mmu_bytes.end())data=d->second;
  return data+control+memory<=mmu_total(owner)&&memory-reserve<=mmu_shared_capacity(owner)-mmu_shared_used(owner);
 }
 void switch_packet_transmit(shared_ptr<SimPacket>p,const string&port,int ingress,function<void()>arrival,function<void()>on_start){
  string owner=switch_owner(port);
  bool tail_trim=false;
  if(tail_enabled() && !p->header){
   const MmuPg& pg=switch_pgs[owner][ingress];
   const uint64_t reserve=min<uint64_t>(p->memory,8*KiB-pg.reserve_used);
   const uint64_t request=pg.xoff?0:p->memory-reserve;
   const uint64_t free=mmu_shared_capacity(owner)-mmu_shared_used(owner);
   tail_trim=pretrim::exceeds_tail_threshold(tail_egress_shared(owner,port),free,request);
  }
  if(tail_trim || (lossy_switch&&!p->header&&!lossy_full_fits(owner,ingress,p->memory))){
   uint32_t original=p->memory;p->pretrim_origin=false;p->last_hop_trim=port.find("-nic")!=string::npos;
   p->header=true;p->feedback_reason="trim_feedback";p->missing_seq=p->seq;p->memory=HEADER_MEMORY;p->wire=HEADER_WIRE;
   note_trim(p);
   LIGHT_TRACE("trim","\"reason\":\""+string(tail_trim?"egress_dynamic_threshold":"buffer_overflow")+"\",\"pretrim\":false,\"lh\":"+string(p->last_hop_trim?"true":"false")+",\"flow\":\""+flows[p->flow].name+"\",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"trim_switch\":\""+owner+"\",\"egress_port\":\""+port+"\",\"ingress_pg\":"+to_string(ingress)+",\"released_bytes\":"+to_string(original-HEADER_MEMORY)+",\"shared_free\":"+to_string(mmu_shared_capacity(owner)-mmu_shared_used(owner)));
  }
  if(p->header){
   if(port.find("-nic")!=string::npos)arrival=[this,p](){receive_trim_header(p);};
   transmit(port+"-control",p->wire,arrival,-1,HEADER_MEMORY,false,on_start,-1,function<bool()>(),nullptr,true);
  }else transmit(port,p->wire,arrival,ingress,p->memory,false,[this,p,owner,port,on_start](){mark_switch_dequeue(p,owner,port);if(on_start)on_start();});
 }
 void hybrid_observe_admission(shared_ptr<SimPacket>p,const string&stage,const string&owner,int ingress,const string&port){
  if(!hybrid_observation_enabled||(light_summary&&owner!="leaf7"))return;
  auto queue=switch_queue_bytes.find(port);auto pause=data_port_paused.find(port);
  uint64_t q=queue==switch_queue_bytes.end()?0:queue->second;bool paused=pause!=data_port_paused.end()&&pause->second;
  LIGHT_TRACE("switch_admission","\"stage\":\""+stage+"\",\"switch\":\""+owner+"\",\"flow\":\""+flows[p->flow].name+"\",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"ingress\":"+to_string(ingress)+",\"egress\":\""+port+"\",\"priority\":3,\"queue_bytes\":"+to_string(q)+",\"memory_bytes\":"+to_string(p->memory)+",\"dst\":"+to_string(p->dst)+",\"paused\":"+(paused?"true":"false")+",\"phase\":\"pre_decision\"");
 }
 bool local_to_leaf(const SimPacket& packet) const {
  return leaf_of_nic(packet.src)==leaf_of_nic(packet.dst);
 }
 int destination_ingress(const shared_ptr<SimPacket>& p) const {
  return local_to_leaf(*p) ? nic_offset(p->src) : spine_ingress_base()+p->spine;
 }
 // Feedback has already arrived at the receiver's Leaf.
 void feedback_to_source_leaf(shared_ptr<SimPacket> p,function<void()> arrival){
  if(local_to_leaf(*p)){arrival();return;}
  string spine="spine"+to_string(route_usable(flows[p->flow].feedback_spine));
  transmit("leaf"+to_string(leaf_of_nic(p->dst))+"-"+spine+"-control",64,[this,p,spine,arrival](){
   transmit(spine+"-leaf"+to_string(leaf_of_nic(p->src))+"-control",64,arrival);
  });
 }
 void route_to_leaf(shared_ptr<SimPacket>p){string first="nic"+to_string(p->src)+"-leaf"+to_string(leaf_of_nic(p->src));simtime_picosec e0=ev.now();transmit(first,p->wire,[this,p](){schedule(ev.now()+PIPELINE,[this,p](){if(local_to_leaf(*p)){at_leaf(p);return;}string second="leaf"+to_string(leaf_of_nic(p->src))+"-spine"+to_string(p->spine);simtime_picosec e1=ev.now();hybrid_observe_admission(p,"sourceLeaf","leaf"+to_string(leaf_of_nic(p->src)),nic_offset(p->src),second);switch_packet_transmit(p,second,nic_offset(p->src),[this,p](){schedule(ev.now()+PIPELINE,[this,p](){at_spine(p);});},packet_hop_start(p,second,e1));});},-1,0,false,packet_hop_start(p,first,e0),p->flow,unordered_enabled?function<bool()>([this,p](){return pretrim::unordered_retransmission_needed(p->retransmit,flows[p->flow].outstanding_psns.count(p->psn),p->attempt,latest_retrans_attempt[p->psn]);}):function<bool()>(),p);}
 void receive_trim_header(shared_ptr<SimPacket>p){process_nic_control(p->dst,"trim_header",[this,p](){LIGHT_TRACE("header_arrive","\"psn\":"+to_string(p->psn)+",\"dst\":"+to_string(p->dst)+",\"pretrim\":"+(p->pretrim_origin?"true":"false")+",\"lh\":"+(p->last_hop_trim?"true":"false")+",\"ce\":"+(p->ecn?"true":"false")+",\"attempt\":"+to_string(p->attempt));if(p->ecn)maybe_send_cnp(p);if(!nack_pending.count(p->psn)||p->attempt>latest_nack_attempt[p->psn]){nack_pending.insert(p->psn);nack_reason_sent.insert(make_pair(p->psn,string("trim_feedback")));latest_nack_attempt[p->psn]=p->attempt;send_nack(p);arm_nack_refresh(p);}});}
 void at_spine(shared_ptr<SimPacket>p){
  string owner="spine"+to_string(p->spine),port=owner+"-leaf"+to_string(leaf_of_nic(p->dst));uint64_t q=switch_queue_bytes[port];bool gate=data_port_paused[port];hybrid_observe_admission(p,"Spine",owner,leaf_of_nic(p->src),port);
  simtime_picosec enqueued=ev.now();switch_packet_transmit(p,port,leaf_of_nic(p->src),[this,p](){bool slow=p->spine==0&&(scenario=="asymmetric_paths"||(scenario=="path_probe_recovery"&&ev.now()<us(100)));simtime_picosec extra=slow?us(20):0;schedule(ev.now()+PIPELINE+extra,[this,p](){at_leaf(p);});},packet_hop_start(p,port,enqueued));
 }
 // One delivered occupancy batch per Leaf. Each NIC-facing queue has its own PFC gate.
 map<string,pretrim::BetaSnapshot> trim_beta_batch;
 uint64_t snapshot_trims=0;
 map<string,uint64_t> adaptive_installed;
 map<string,pretrim::TrimExecutionState> trim_observed;
 uint64_t trim_max_pg(const string& owner) const {
  uint64_t result=0;auto it=switch_pgs.find(owner);
  if(it!=switch_pgs.end())for(const auto& pg:it->second)result=max(result,pg.second.bytes);
  return result;
 }
 uint64_t trim_max_contributing_pg(const string& owner,const string& port) const {
  auto egress=ports.find(port);
  if(egress==ports.end())return 0;
  uint64_t max_pg=0;
  for(const auto& member:egress->second.resident_pgs)
   max_pg=max(max_pg,switch_pgs.at(owner).at(member.first).bytes);
  return max_pg;
 }
 uint64_t trim_current_xoff(const string& owner) const {
  return 8*KiB+(mmu_shared_capacity(owner)-mmu_shared_used(owner))/8;
 }
 uint64_t compute_trim_limit(const string& owner) const {
  return pretrim::trim_limit(trim_threshold_policy,trim_threshold_bytes,trim_ingress_rho_ppm,
   trim_ingress_margin_bytes,trim_current_xoff(owner),trim_max_pg(owner));
 }
 void update_trim_ingress(const string& owner){
  if(!pretrim||!pretrim::uses_ingress_gate(trim_threshold_policy)||owner.find("leaf")!=0)return;
  const uint64_t xoff=trim_current_xoff(owner);
  const uint64_t limit=pretrim::ingress_trim_limit(xoff,trim_ingress_margin_bytes);
  for(auto& item:trim_observed){
   const string& port=item.first;if(port.substr(0,port.find('-'))!=owner)continue;
   auto& state=item.second;
   const bool before=state.ingress_gate.active;
   const bool use_xon=trim_threshold_policy==pretrim::TrimThresholdPolicy::IngressXon;
   if(use_xon ? (!before && !state.paused) : state.paused==before)continue;
   const uint64_t max_pg=trim_max_contributing_pg(owner,port);
   if(state.ingress_gate.update(state.paused,max_pg,limit,use_xon)!=before)
    LIGHT_TRACE("trim_execution_ingress_gate","\"port\":\""+port+"\",\"priority\":3,\"active\":"+(state.ingress_gate.active?"true":"false")+
     ",\"observed_paused\":"+(state.paused?"true":"false")+",\"actual_paused\":"+(data_port_paused[port]?"true":"false")+
     ",\"limit_bytes\":"+to_string(limit)+",\"max_contributing_pg_bytes\":"+to_string(max_pg)+",\"xoff_bytes\":"+to_string(xoff));
  }
 }
 void observe_trim_pause(const string& port,bool sampled_pause,simtime_picosec sampled_at,uint64_t sampled_q=0){
  if(!pretrim||trim_adaptive_gamma>0||topology_profile!="leaf8x16")return;
  string owner=port.substr(0,port.find('-'));auto& state=trim_observed[port];
  // Install TX limits when the PFC read becomes visible. Ingress reads its limit live.
  const bool pause_alpha=pretrim::uses_pause_alpha(trim_threshold_policy);
  bool changed=state.sample(sampled_pause,sampled_at,[this,&owner,pause_alpha](){return pause_alpha||pretrim::uses_ingress_gate(trim_threshold_policy)||pretrim::uses_snapshot_beta(trim_threshold_policy)?UINT64_MAX:compute_trim_limit(owner);});
  if(pause_alpha && changed){
   const auto& c=trim_beta_batch.at(owner);
   pretrim::PauseAlpha selection{0,false};
   if(state.paused)selection=pretrim::relative_pause_alpha(mmu_shared_capacity(owner),sampled_q,c.xoff,c.pg,trim_ingress_margin_bytes);
   if(state.paused && trim_threshold_policy==pretrim::TrimThresholdPolicy::FixedAlpha128)
    selection.divisor=128;
   state.pause_alpha_divisor=selection.divisor;
   cout<<"{\"event\":\"pause_alpha_gate\",\"port\":\""<<port<<"\",\"time_us\":"<<timeAsUs(ev.now())
       <<",\"sample_us\":"<<timeAsUs(sampled_at)<<",\"episode\":"<<state.episode<<",\"paused\":"<<(state.paused?"true":"false")
       <<",\"pg\":"<<c.pg<<",\"xoff\":"<<c.xoff<<",\"sampled_free\":"<<c.sampled_free
       <<",\"sample_q\":"<<sampled_q<<",\"capacity\":"<<mmu_shared_capacity(owner)<<",\"divisor\":"<<selection.divisor<<",\"within_budget\":"<<(selection.within_budget?"true":"false")
       <<",\"cumulative_trims\":"<<snapshot_trims<<"}\n";
  }
  if(pretrim::uses_snapshot_beta(trim_threshold_policy) && (state.paused || changed)){
   const auto& c=trim_beta_batch.at(owner);
   cout<<"{\"event\":\"snapshot_gate\",\"port\":\""<<port<<"\",\"time_us\":"<<timeAsUs(ev.now())
       <<",\"sample_us\":"<<timeAsUs(sampled_at)<<",\"paused\":"<<(state.paused?"true":"false")
       <<",\"pg\":"<<c.pg<<",\"xoff\":"<<c.xoff<<",\"num\":"<<c.num<<",\"den\":"<<c.den
       <<",\"cumulative_trims\":"<<snapshot_trims<<"}\n";
  }
  if(changed){
   LIGHT_TRACE("trim_execution_sample","\"port\":\""+port+"\",\"priority\":3,\"model\":\""+trim_execution_model+"\",\"sample_us\":"+to_string(timeAsUs(sampled_at))+
    ",\"observed_paused\":"+(state.paused?"true":"false")+",\"actual_paused\":"+(data_port_paused[port]?"true":"false")+",\"observed_episode\":"+to_string(state.episode)+
    ",\"policy\":\""+pretrim::trim_policy_name(trim_threshold_policy)+"\",\"limit_bytes\":"+(state.limit==UINT64_MAX?string("null"):to_string(state.limit))+
    ",\"xoff_bytes\":"+to_string(trim_current_xoff(owner))+",\"max_pg_bytes\":"+to_string(trim_max_pg(owner))+
    ",\"shared_free_bytes\":"+to_string(mmu_shared_capacity(owner)-mmu_shared_used(owner))+",\"queue_bytes\":"+to_string(switch_queue_bytes[port]));
   update_trim_ingress(owner);
  }
 }
 void poll_trim_execution(){
  // Capture PFC and occupancy together, then publish after the configured read delay.
  // Never re-read physical PAUSE in the delivery callback to "repair" stale data.
  vector<tuple<string,bool,uint64_t>> sampled;
  map<string,pretrim::BetaSnapshot> batch;
  const bool pause_alpha=pretrim::uses_pause_alpha(trim_threshold_policy);
  if(pause_alpha || pretrim::uses_snapshot_beta(trim_threshold_policy)){
   for(int leaf=0;leaf<leaf_count;++leaf){
    const string owner="leaf"+to_string(leaf);
    const uint64_t pg=trim_max_pg(owner),xoff=trim_current_xoff(owner);
    if(pause_alpha)
     batch.emplace(owner,pretrim::BetaSnapshot{pg,xoff,0,1,mmu_shared_capacity(owner)-mmu_shared_used(owner)});
    else
     batch.emplace(owner,pretrim::BetaSnapshot::from_alpha16(pg,xoff,trim_ingress_margin_bytes,
       trim_threshold_policy==pretrim::TrimThresholdPolicy::DiscreteBeta));
   }
  }
  for(int leaf=0;leaf<leaf_count;++leaf)for(int n=0;n<nics_per_leaf;++n){
   string port="leaf"+to_string(leaf)+"-nic"+to_string(leaf*nics_per_leaf+n);
   sampled.emplace_back(port,data_port_paused[port],pause_alpha?special_q(port):0);
  }
  auto sampled_at=ev.now();
  schedule(sampled_at+timeFromUs(trim_pfc_read_delay_us),[this,sampled,sampled_at,batch]() mutable {
   if(!batch.empty())trim_beta_batch.swap(batch);
   for(const auto& item:sampled)observe_trim_pause(get<0>(item),get<1>(item),sampled_at,get<2>(item));
  });
  if(ev.now()+timeFromUs(trim_pfc_poll_us)<us(wiring_end_us))schedule(ev.now()+timeFromUs(trim_pfc_poll_us),[this](){poll_trim_execution();});
 }
 void poll_trim_threshold(){
  for(int leaf=0;leaf<leaf_count;++leaf){
   string owner="leaf"+to_string(leaf);uint64_t free=mmu_shared_capacity(owner)-mmu_shared_used(owner);
   for(int n=0;n<nics_per_leaf;++n){
    string port=owner+"-nic"+to_string(leaf*nics_per_leaf+n);
    bool paused=data_port_paused[port];uint64_t q=switch_queue_bytes[port];
    uint64_t k=paused?pretrim::adaptive_threshold(free,q,trim_adaptive_gamma):UINT64_MAX;
    auto sampled=ev.now();auto margin=current_switch_min_margin(owner);
    schedule(sampled+timeFromUs(trim_writeback_us),[this,port,k,free,q,paused,sampled,margin](){
     adaptive_installed[port]=k;
     if(paused)trace0("adaptive_threshold_install","\"port\":\""+port+"\",\"sample_us\":"+to_string(timeAsUs(sampled))+",\"shared_free\":"+to_string(free)+",\"egress_bytes\":"+to_string(q)+",\"threshold_bytes\":"+to_string(k)+",\"sample_min_margin\":"+to_string(margin)+",\"currently_paused\":"+(data_port_paused[port]?"true":"false"));
    });
   }
  }
  if(ev.now()+timeFromUs(trim_poll_us+trim_writeback_us)<us(wiring_end_us))schedule(ev.now()+timeFromUs(trim_poll_us),[this](){poll_trim_threshold();});
 }
 void at_leaf(shared_ptr<SimPacket>p){
  if(p->header){string port="leaf"+to_string(leaf_of_nic(p->dst))+"-nic"+to_string(p->dst);switch_packet_transmit(p,port,destination_ingress(p),[this,p](){receive_trim_header(p);},packet_hop_start(p,port,ev.now()));return;}
  string owner="leaf"+to_string(leaf_of_nic(p->dst)),port=owner+"-nic"+to_string(p->dst);uint64_t q=switch_queue_bytes[port];hybrid_observe_admission(p,"destLeaf",owner,destination_ingress(p),port);
  bool actual_gate=data_port_paused[port];if(actual_gate)gate_peak_by_port[port]=max(gate_peak_by_port[port],q+p->memory);
  bool legacy_receiver=topology_profile=="legacy32"&&p->dst==28;
  uint64_t active_threshold=trim_threshold_bytes;
  if(trim_adaptive_gamma>0){auto it=adaptive_installed.find(port);active_threshold=it==adaptive_installed.end()?UINT64_MAX:it->second;}
  bool observed_gate=actual_gate;
  uint64_t observed_episode=0,limit_sample_time=ev.now();
  if(trim_execution_model=="polled"||trim_new_policy_explicit){
   const auto& state=trim_observed[port];observed_gate=state.paused;
   active_threshold=state.limit;observed_episode=state.episode;limit_sample_time=state.sample_time;
  }else if(actual_gate){
   auto it=trim_observed.find(port);
   if(it!=trim_observed.end()){observed_episode=it->second.episode;limit_sample_time=it->second.sample_time;}
  }
  const bool ingress_policy=pretrim::uses_ingress_gate(trim_threshold_policy);
  if(ingress_policy)active_threshold=pretrim::ingress_trim_limit(trim_current_xoff(owner),trim_ingress_margin_bytes);
  if(observed_gate && pretrim::uses_snapshot_beta(trim_threshold_policy)){
   active_threshold=trim_beta_batch.at(owner).limit(mmu_shared_capacity(owner)-mmu_shared_used(owner));
  }
  if(observed_gate && pretrim::uses_pause_alpha(trim_threshold_policy)){
   active_threshold=(mmu_shared_capacity(owner)-mmu_shared_used(owner))/trim_observed.at(port).pause_alpha_divisor;
  }
  const uint64_t trim_threshold_bytes=active_threshold; // Existing decision/trim logs must report the installed threshold.
  const bool effective_trim_gate=ingress_policy?trim_observed[port].ingress_gate.active:observed_gate;
  const bool generic_trim=!legacy_receiver&&pretrim&&pretrim::trim_compare(trim_threshold_policy,effective_trim_gate,q,p->memory,active_threshold);
  if(generic_trim && (pretrim::uses_snapshot_beta(trim_threshold_policy)||pretrim::uses_pause_alpha(trim_threshold_policy)))++snapshot_trims;
  if(pretrim&&(actual_gate||observed_gate||effective_trim_gate)&&(trim_new_policy_explicit||trim_execution_explicit))LIGHT_TRACE("trim_execution_decision",
   "\"port\":\""+port+"\",\"priority\":3,\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+
   ",\"model\":\""+trim_execution_model+"\",\"policy\":\""+pretrim::trim_policy_name(trim_threshold_policy)+
   "\",\"limit_kind\":\""+(ingress_policy?string("ingress_pg"):string("egress_tx"))+
   "\",\"actual_paused\":"+(actual_gate?"true":"false")+",\"observed_paused\":"+(observed_gate?"true":"false")+
   ",\"effective_trim_gate\":"+(effective_trim_gate?"true":"false")+
   ",\"observed_episode\":"+to_string(observed_episode)+",\"sample_us\":"+to_string(timeAsUs(limit_sample_time))+
   ",\"limit_bytes\":"+(active_threshold==UINT64_MAX?string("null"):to_string(active_threshold))+
   ",\"ingress_gate_active\":"+(ingress_policy&&effective_trim_gate?"true":"false")+
   (ingress_policy?",\"max_contributing_pg_bytes\":"+to_string(trim_max_contributing_pg(owner,port)):"")+
   ",\"queue_bytes\":"+to_string(q)+",\"packet_bytes\":"+to_string(p->memory)+",\"max_pg_bytes\":"+to_string(trim_max_pg(owner))+
   ",\"xoff_bytes\":"+to_string(trim_current_xoff(owner))+",\"trim\":"+(generic_trim?"true":"false"));
  if(generic_trim&&trim_adaptive_gamma>0)trace0("adaptive_trim","\"port\":\""+port+"\",\"psn\":"+to_string(p->psn)+",\"queue_bytes\":"+to_string(q)+",\"threshold_bytes\":"+to_string(active_threshold)+",\"min_margin\":"+to_string(current_switch_min_margin(owner)));
  if(hybrid_observation_enabled)LIGHT_TRACE("hybrid_trim_decision","\"flow\":\""+flows[p->flow].name+"\",\"egress\":\""+port+"\",\"queue_bytes\":"+to_string(q)+",\"threshold_bytes\":"+to_string(trim_threshold_bytes)+",\"egress_paused\":"+(actual_gate?"true":"false")+",\"actual_trim\":"+(generic_trim?"true":"false"));
  if(generic_trim&&!first_actual_trim)first_actual_trim=ev.now();
  if(generic_trim){p->pretrim_origin=paused_gate&&effective_trim_gate;p->last_hop_trim=true;uint32_t original=p->memory;if(trim_ce!="preserve")p->ecn=false;mark_trim_induced_ce(p,owner,effective_trim_gate);LIGHT_TRACE("pretrim_mark","\"flow\":\""+flows[p->flow].name+"\",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"pretrim\":"+(p->pretrim_origin?"true":"false")+",\"lh\":"+(p->last_hop_trim?"true":"false"));p->header=true;p->feedback_reason="trim_feedback";p->missing_seq=p->seq;p->memory=HEADER_MEMORY;p->wire=HEADER_WIRE;note_trim(p);LIGHT_TRACE("trim","\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"trim_switch\":\""+owner+"\",\"ingress_pg\":"+to_string(destination_ingress(p))+",\"egress_port\":\""+port+"\",\"queue_bytes\":"+to_string(q)+",\"threshold_bytes\":"+to_string(trim_threshold_bytes)+",\"gate_open\":"+(effective_trim_gate?"true":"false")+",\"egress_paused\":"+(actual_gate?"true":"false")+",\"released_bytes\":"+to_string(original-HEADER_MEMORY)+",\"ce\":"+(p->ecn?"true":"false"));transmit(port+"-control",p->wire,[this,p](){receive_trim_header(p);},-1,HEADER_MEMORY,false,function<void()>(),-1,function<bool()>(),nullptr,true);return;}
  if(!legacy_receiver){deliver_host(p);return;}string z="\"psn\":"+to_string(p->psn)+",\"ingress\":"+to_string(p->ingress);LIGHT_TRACE("data_enqueue",z);if(paused_gate&&actual_gate)gate_max_data=max(gate_max_data,leaf_data_bytes+p->memory);bool pre_gate=!paused_gate||actual_gate;bool t=(pretrim&&pre_gate&&leaf_data_bytes+p->memory>trim_threshold_bytes)||(late_trim&&physical+p->memory>leaf_total_bytes-256*KiB);if(t&&trim_ce!="preserve")p->ecn=false;if(t&&p->ecn)LIGHT_TRACE("trim_ce_mark","\"psn\":"+to_string(p->psn)+",\"queue_bytes\":"+to_string(q));
  uint64_t other=switch_mmu_bytes["leaf3"]+control_queued["leaf3"];
  if(t){uint32_t original=p->memory;p->pretrim_origin=paused_gate&&leaf_paused;p->last_hop_trim=true;if(other+physical-control_bytes+HEADER_MEMORY>leaf_total_bytes){admission_drops++;LIGHT_TRACE("admission_drop",z+",\"switch\":\"leaf3\",\"request\":"+to_string(HEADER_MEMORY));return;}LIGHT_TRACE("pretrim_mark","\"flow\":\""+flows[p->flow].name+"\",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"pretrim\":"+(p->pretrim_origin?"true":"false")+",\"lh\":"+(p->last_hop_trim?"true":"false"));p->header=true;p->feedback_reason="trim_feedback";p->missing_seq=p->seq;p->memory=HEADER_MEMORY;p->wire=HEADER_WIRE;physical+=HEADER_MEMORY;control_bytes+=HEADER_MEMORY;header_physical_peak=max(header_physical_peak,control_bytes);physical_peak=max(physical_peak,physical);switch_mmu_peak["leaf3"]=max(switch_mmu_peak["leaf3"],other+physical-control_bytes);note_trim(p);LIGHT_TRACE("trim",z+",\"released_bytes\":"+to_string(original-HEADER_MEMORY)+",\"ce\":"+(p->ecn?"true":"false"));transmit("leaf3-nic28-control",p->wire,[this,p](){physical-=p->memory;control_bytes-=p->memory;receive_trim_header(p);},-1,HEADER_MEMORY,false,function<void()>(),-1,function<bool()>(),nullptr,true);}
  else{int ingress=destination_ingress(p);leaf_data_bytes+=p->memory;ingress_bytes[ingress]+=p->memory;transmit("leaf3-nic28-data",p->wire,[this,p](){endpoint_receive(p);},ingress,p->memory,false,[this,p,ingress](){leaf_data_bytes-=p->memory;ingress_bytes[ingress]-=p->memory;mark_switch_dequeue(p,"leaf3","leaf3-nic28");LIGHT_TRACE("egress_service","\"port\":\"leaf3-nic28\",\"psn\":"+to_string(p->psn)+",\"wire_bytes\":"+to_string(p->wire));});}
 }
 void drain_leaf(){try_service("leaf3-nic28");}
 uint64_t shared_capacity()const{return leaf_total_bytes-256*KiB-16*8*KiB-16*study_headroom_bytes;}uint64_t shared_used()const{uint64_t n=mmu_shared_used("leaf3");for(auto&x:ingress_bytes)n+=x.second>8*KiB?x.second-8*KiB:0;return min(n,shared_capacity());}
 void check_mmu(){
  uint64_t xoff=8*KiB+(shared_capacity()-min(shared_capacity(),shared_used()))/8;
  uint64_t xon=study_xon(xoff,study_hysteresis_bytes);
  for(auto&x:ingress_bytes){
   int64_t m=(int64_t)xoff-(int64_t)x.second;min_margin=min(min_margin,m);
   string z="\"ingress\":"+to_string(x.first)+",\"occupancy\":"+to_string(x.second)+",\"xoff\":"+to_string(xoff)+",\"xon\":"+to_string(xon)+",\"physical\":"+to_string(physical);LIGHT_TRACE("mmu_check",z);
   if(x.second>=xoff&&!ingress_paused[x.first]){ingress_paused[x.first]=true;pfc_events++;pfc_affected_ports.insert(x.first);if(!first_fabric_xoff)first_fabric_xoff=ev.now();LIGHT_TRACE("mmu_pfc_xoff",z);emit_mmu_pfc(x.first,true,false);}
   else if(x.second<=xon&&ingress_paused[x.first]){ingress_paused[x.first]=false;LIGHT_TRACE("mmu_pfc_xon",z);emit_mmu_pfc(x.first,false,false);}
  }
 }
 void maybe_send_cnp(shared_ptr<SimPacket>p){if(dcqcn_model=="nvidia-barre"&&dcqcn_mlx_states.count(p->flow)){if(p->ecn)nvidia_np_ce(p);return;}if(dcqcn_feedback=="ack-ce"&&dcqcn_mlx_states.count(p->flow))return;if(!common_cc(p->flow)&&!artifact_qp(p->flow)&&(qp_protocol(p->flow)=="dcqcn"||qp_protocol(p->flow)=="glb")&&p->ecn){
  bool allowed=!last_cnp.count(p->flow)||ev.now()-last_cnp[p->flow]>=timeFromUs(dcqcn_model=="mlx"?dcqcn_mlx_config.cnp_us:50);
  LIGHT_TRACE("cnp_decision","\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"flow\":\""+flows[p->flow].name+"\",\"header\":"+(p->header?"true":"false")+",\"native_ce\":"+((p->header?p->native_ce:p->ecn)?"true":"false")+",\"induced_ce\":"+(p->induced_ce?"true":"false")+",\"sent\":"+(allowed?"true":"false"));
  if(allowed){last_cnp[p->flow]=ev.now();send_cnp(p);}
 }}
 void send_overflow_nack(shared_ptr<SimPacket>arrival,uint64_t missing,pretrim::RxResult result){if(unordered_enabled){unordered_overflow(arrival,missing,result);return;}
  reorder_overflows++;
  if(arrival->retransmit)LIGHT_TRACE("retransmission_rejected","\"psn\":"+to_string(arrival->psn)+",\"attempt\":"+to_string(arrival->attempt)+",\"sender_state_mutated\":false");
  string reason=result==pretrim::RxResult::DISTANCE_OVERFLOW?"psn_distance_overflow":(result==pretrim::RxResult::RESOURCE_OVERFLOW?"shared_rx_resource_exhaustion":"nic_rx_capacity_exhaustion");
  string role=flow_role_name(flows[arrival->flow].role);
  if(result==pretrim::RxResult::DISTANCE_OVERFLOW)role_distance_overflow[role]++;else if(result==pretrim::RxResult::RESOURCE_OVERFLOW)role_resource_overflow[role]++;else role_capacity_overflow[role]++;
  auto it=original_packets.find(make_pair(arrival->flow,missing));
  shared_ptr<SimPacket>target=it==original_packets.end()?make_shared<SimPacket>(*arrival):make_shared<SimPacket>(*it->second);
  target->feedback_reason=reason;target->missing_seq=missing;target->rejected_psn=arrival->psn;target->rejected_seq=arrival->seq;target->rejected_attempt=arrival->attempt;
  LIGHT_TRACE("rx_window_overflow","\"rejected_psn\":"+to_string(arrival->psn)+",\"rejected_seq\":"+to_string(arrival->seq)+",\"rejected_attempt\":"+to_string(arrival->attempt)+",\"missing_psn\":"+to_string(target->psn)+",\"missing_seq\":"+to_string(missing)+",\"nack_target_psn\":"+to_string(target->psn)+",\"reason\":\""+(result==pretrim::RxResult::DISTANCE_OVERFLOW?"distance":(result==pretrim::RxResult::RESOURCE_OVERFLOW?"resource":"capacity"))+"\",\"metadata_used\":"+to_string(rx_metadata_budget.used()));
  // Feedback coalescing is per rejected attempt, not merely per blocking
  // missing PSN.  Otherwise a later rejected tail packet is never represented
  // at the sender and can only recover through RTO.
  if(rejected_feedback_deduper.should_send(target->psn,reason,arrival->psn,
                                           arrival->attempt)){nack_pending.insert(target->psn);latest_nack_attempt[target->psn]=target->attempt;send_nack(target);arm_nack_refresh(target);}
 }
 void endpoint_pfc(int nic,bool x,bool refresh){
  EndpointState&e=endpoints[nic];
  if(refresh)LIGHT_TRACE("nic_pfc_refresh","\"nic\":"+to_string(nic)+",\"occupancy\":"+to_string(e.rx_bytes));
  string reverse="nic"+to_string(nic)+"-leaf"+to_string(leaf_of_nic(nic));
  transmit_pfc(reverse,[this,nic,x](){
   EndpointState&e=endpoints[nic];int leaf=leaf_of_nic(nic);string port="leaf"+to_string(leaf)+"-nic"+to_string(nic);uint64_t epoch=++e.pfc_epoch;
   bool was=data_port_paused[port];if(x&&!was)port_pause_start[port]=ev.now();if(!x&&was)port_pause_total[port]+=ev.now()-port_pause_start[port];
   data_port_paused[port]=x;event_pfc_change(nic,x,was);LIGHT_TRACE("NIC_PFC_RX","\"nic\":"+to_string(nic)+",\"leaf\":"+to_string(leaf)+",\"port\":\""+port+"\",\"xoff\":"+(x?"true":"false")+",\"refresh\":"+((x&&was)?"true":"false"));if(trim_execution_model=="ideal")observe_trim_pause(port,x,ev.now());
   if(x&&!was){uint64_t q=switch_queue_bytes[port];gate_q0_by_port[port]=q;gate_peak_by_port[port]=q;if(nic==28&&paused_gate&&gate_q0==UINT64_MAX){gate_q0=leaf_data_bytes;gate_max_data=gate_q0;gate_other_bytes=physical>=leaf_data_bytes?physical-leaf_data_bytes:0;gate_xoff=8*KiB+(shared_capacity()-min(shared_capacity(),shared_used()))/8;}LIGHT_TRACE("trim_gate_open","\"nic\":"+to_string(nic)+",\"port\":\""+port+"\",\"q0\":"+to_string(q)+",\"threshold\":"+to_string(trim_threshold_bytes)+",\"bound_base\":"+to_string(max<uint64_t>(q,trim_threshold_bytes)));}LIGHT_TRACE(x?"leaf_data_pause":"leaf_data_resume","\"nic\":"+to_string(nic)+",\"port\":\""+port+"\"");
   if(!x){try_service(port);return;}
   schedule(ev.now()+us(8),[this,nic,leaf,port,epoch](){EndpointState&e=endpoints[nic];if(e.pfc_epoch==epoch&&data_port_paused[port]){port_pause_total[port]+=ev.now()-port_pause_start[port];data_port_paused[port]=false;event_pfc_change(nic,false,true);LIGHT_TRACE("leaf_pfc_expire","\"nic\":"+to_string(nic)+",\"port\":\""+port+"\"");if(trim_execution_model=="ideal")observe_trim_pause(port,false,ev.now());try_service(port);}});
  });
  if(x)schedule(ev.now()+us(4),[this,nic](){if(endpoints[nic].pfc)endpoint_pfc(nic,true,true);});
 }
 void set_endpoint_pfc(int nic,bool x){EndpointState&e=endpoints[nic];e.pfc=x;LIGHT_TRACE(x?"nic_pfc_xoff":"nic_pfc_xon","\"nic\":"+to_string(nic)+",\"occupancy\":"+to_string(e.rx_bytes));endpoint_pfc(nic,x,false);}
 void start_endpoint_consume(int nic){
  EndpointState&e=endpoints[nic];if(!e.consuming||e.busy||e.rx.empty())return;e.busy=true;
  simtime_picosec service=(simtime_picosec)((double)e.rx.front()->memory*8e3/e.consume_gbps);LIGHT_TRACE("host_consume_service","\"nic\":"+to_string(nic)+",\"psn\":"+to_string(e.rx.front()->psn)+",\"rate_gbps\":"+to_string(e.consume_gbps)+",\"memory_bytes\":"+to_string(e.rx.front()->memory)+",\"finish_us\":"+to_string(timeAsUs(ev.now()+service)));
  schedule(ev.now()+service,[this,nic](){EndpointState&e=endpoints[nic];auto p=e.rx.front();e.rx.pop_front();unordered_consume(p);e.rx_bytes-=p->memory;rx_bytes-=p->memory;if(endpoint_payload_capacity.count(nic))endpoint_payload_capacity[nic]->release(p->memory);e.busy=false;check_rx_accounting(nic);LIGHT_TRACE("nic_rx_consume","\"nic\":"+to_string(nic)+",\"psn\":"+to_string(p->psn)+",\"occupancy\":"+to_string(e.rx_bytes)+",\"capacity_used\":"+to_string(endpoint_payload_capacity[nic]->used()));if(e.pfc&&e.rx_bytes<=256*KiB)set_endpoint_pfc(nic,false);start_endpoint_consume(nic);});
 }
 void endpoint_receive(shared_ptr<SimPacket>p){
  FlowState&f=flows[p->flow];auto&window=*rx_windows[p->flow];uint64_t before=window.next_expected(),metadata_before=window.occupancy();if(!endpoint_payload_capacity.count(p->dst))endpoint_payload_capacity[p->dst].reset(new pretrim::RxPayloadCapacity(nic_rx_capacity_bytes));study_data_arrival(p,before);pretrim::RxResult result=window.accept_data(p->seq,endpoint_payload_capacity[p->dst].get(),p->memory);observe_rx_metadata(p->dst,metadata_before,window.occupancy(),result);bool accepted=result==pretrim::RxResult::CONTIGUOUS||result==pretrim::RxResult::OUT_OF_ORDER;bool duplicate=result==pretrim::RxResult::DUPLICATE||result==pretrim::RxResult::OLD;
  if(duplicate){
   duplicate_full_arrivals++;LIGHT_TRACE("duplicate_payload_arrive","\"psn\":"+to_string(p->psn)+",\"seq\":"+to_string(p->seq));
   // OLD/DUPLICATE did not acquire payload capacity. Preserve feedback, but
   // never enqueue a second resident copy or release somebody else's bytes.
   p->rx_unique=false;p->cumulative_ack=window.next_expected();maybe_send_cnp(p);send_ack(p);
   nack_pending.erase(p->psn);++nack_epoch[p->psn];check_rx_accounting(p->dst);return;
  }
  if(result==pretrim::RxResult::DISTANCE_OVERFLOW||result==pretrim::RxResult::RESOURCE_OVERFLOW||result==pretrim::RxResult::CAPACITY_OVERFLOW){if(result==pretrim::RxResult::CAPACITY_OVERFLOW){rx_capacity_rejections++;LIGHT_TRACE("nic_rx_capacity_reject","\"nic\":"+to_string(p->dst)+",\"psn\":"+to_string(p->psn)+",\"used\":"+to_string(endpoint_payload_capacity[p->dst]->used())+",\"request\":"+to_string(p->memory)+",\"capacity\":"+to_string(nic_rx_capacity_bytes));}send_overflow_nack(p,before,result);return;}
  EndpointState&e=endpoints[p->dst];e.rx_bytes+=p->memory;rx_bytes+=p->memory;e.rx.push_back(p);check_rx_accounting(p->dst);LIGHT_TRACE("nic_rx_enqueue","\"nic\":"+to_string(p->dst)+",\"psn\":"+to_string(p->psn)+",\"occupancy\":"+to_string(e.rx_bytes));p->rx_unique=accepted;
  if(accepted){delivered_psn.insert(p->psn);delivered+=p->payload;receiver_unique_admitted+=p->payload;uint64_t contiguous=window.next_expected()-before;uint64_t contiguous_bytes=pretrim::payload_before(f.total_payload_bytes,window.next_expected())-pretrim::payload_before(f.total_payload_bytes,before);if(!unordered_enabled)application_available+=contiguous_bytes;reorder_entries=rx_metadata_budget.used();reorder_peak=max(reorder_peak,reorder_entries);LIGHT_TRACE("rx_unique_admit","\"psn\":"+to_string(p->psn)+",\"seq\":"+to_string(p->seq)+",\"ooo_distance\":"+to_string(p->seq>=before?p->seq-before:0)+",\"metadata_entries\":"+to_string(window.occupancy()));if(contiguous&&!unordered_enabled)LIGHT_TRACE("application_available","\"flow\":\""+f.name+"\",\"through_seq\":"+to_string(window.next_expected()-1)+",\"new_bytes\":"+to_string(contiguous_bytes));LIGHT_TRACE("payload_deliver","\"psn\":"+to_string(p->psn));}
  p->cumulative_ack=window.next_expected();maybe_send_cnp(p);send_ack(p);nack_pending.erase(p->psn);++nack_epoch[p->psn];if(e.rx_bytes>=384*KiB&&!e.pfc)set_endpoint_pfc(p->dst,true);start_endpoint_consume(p->dst);
 }
 void nic_receive(shared_ptr<SimPacket>p){FlowState&f=flows[p->flow];auto&window=*rx_windows[p->flow];uint64_t before=window.next_expected();study_data_arrival(p,before);pretrim::RxResult result=window.accept_data(p->seq);bool accepted=result==pretrim::RxResult::CONTIGUOUS||result==pretrim::RxResult::OUT_OF_ORDER;bool duplicate=result==pretrim::RxResult::DUPLICATE||result==pretrim::RxResult::OLD;if(duplicate){duplicate_full_arrivals++;LIGHT_TRACE("duplicate_payload_arrive","\"psn\":"+to_string(p->psn)+",\"seq\":"+to_string(p->seq));}if(result==pretrim::RxResult::DISTANCE_OVERFLOW||result==pretrim::RxResult::RESOURCE_OVERFLOW){send_overflow_nack(p,before,result);return;}rx_bytes+=p->memory;nic_rx.push_back(p);LIGHT_TRACE("nic_rx_enqueue","\"psn\":"+to_string(p->psn)+",\"occupancy\":"+to_string(rx_bytes));p->rx_unique=accepted;if(accepted){delivered_psn.insert(p->psn);delivered+=p->payload;receiver_unique_admitted+=p->payload;uint64_t contiguous=window.next_expected()-before;uint64_t contiguous_bytes=pretrim::payload_before(f.total_payload_bytes,window.next_expected())-pretrim::payload_before(f.total_payload_bytes,before);if(!unordered_enabled)application_available+=contiguous_bytes;reorder_entries=rx_metadata_budget.used();reorder_peak=max(reorder_peak,reorder_entries);LIGHT_TRACE("rx_unique_admit","\"psn\":"+to_string(p->psn)+",\"seq\":"+to_string(p->seq)+",\"ooo_distance\":"+to_string(p->seq>=before?p->seq-before:0)+",\"metadata_entries\":"+to_string(window.occupancy()));if(contiguous&&!unordered_enabled)LIGHT_TRACE("application_available","\"flow\":\""+f.name+"\",\"through_seq\":"+to_string(window.next_expected()-1)+",\"new_bytes\":"+to_string(contiguous_bytes));LIGHT_TRACE("payload_deliver","\"psn\":"+to_string(p->psn));}p->cumulative_ack=window.next_expected();maybe_send_cnp(p);send_ack(p);nack_pending.erase(p->psn);++nack_epoch[p->psn];if(rx_bytes>=384*KiB&&!nic_pfc)send_nic_pfc(true);start_consume();}
 void start_consume(){if(!consuming||consuming_busy||nic_rx.empty())return;consuming_busy=true;schedule(ev.now()+serialization(nic_rx.front()->memory),[this](){auto p=nic_rx.front();nic_rx.pop_front();rx_bytes-=p->memory;consuming_busy=false;LIGHT_TRACE("nic_rx_consume","\"psn\":"+to_string(p->psn)+",\"occupancy\":"+to_string(rx_bytes));if(nic_pfc&&rx_bytes<=256*KiB)send_nic_pfc(false);start_consume();});}
 void emit_mmu_pfc(int sp,bool x,bool refresh){
  if(refresh){pfc_refresh_frames++;LIGHT_TRACE("mmu_pfc_refresh","\"ingress\":"+to_string(sp));}
  transmit_pfc("leaf3-spine"+to_string(sp),[this,sp,x](){uint64_t epoch=++spine_pfc_epoch[sp];bool was=spine_paused[sp];string port="spine"+to_string(sp)+"-leaf3";if(x&&!was)spine_pause_start[sp]=ev.now();if(!x&&was)spine_pause_total[sp]+=ev.now()-spine_pause_start[sp];spine_paused[sp]=x;data_port_paused[port]=x;LIGHT_TRACE(x?"spine_data_pause":"spine_data_resume","\"spine\":"+to_string(sp)+",\"port\":\""+port+"\"");if(!x){drain_held(port);return;}schedule(ev.now()+us(8),[this,sp,port,epoch](){if(spine_pfc_epoch[sp]==epoch){if(spine_paused[sp])spine_pause_total[sp]+=ev.now()-spine_pause_start[sp];spine_paused[sp]=false;data_port_paused[port]=false;LIGHT_TRACE("spine_pfc_expire","\"spine\":"+to_string(sp));drain_held(port);}});});
  if(x)schedule(ev.now()+us(4),[this,sp](){if(ingress_paused[sp])emit_mmu_pfc(sp,true,true);});
 }
 void emit_nic_pfc(bool x,bool refresh){
  if(refresh)LIGHT_TRACE("nic_pfc_refresh","\"occupancy\":"+to_string(rx_bytes));
  transmit_pfc("nic28-leaf3",[this,x](){uint64_t epoch=++leaf_pfc_epoch;string port="leaf3-nic28";leaf_paused=x;data_port_paused[port]=x;if(x&&paused_gate&&gate_q0==UINT64_MAX){gate_q0=leaf_data_bytes;gate_max_data=gate_q0;gate_other_bytes=physical>=leaf_data_bytes?physical-leaf_data_bytes:0;gate_xoff=8*KiB+(shared_capacity()-min(shared_capacity(),shared_used()))/8;LIGHT_TRACE("trim_gate_open","\"q0\":"+to_string(gate_q0)+",\"threshold\":"+to_string(trim_threshold_bytes)+",\"bound_base\":"+to_string(max<uint64_t>(gate_q0,trim_threshold_bytes))+",\"dynamic_xoff\":"+to_string(gate_xoff)+",\"other_bytes\":"+to_string(gate_other_bytes));}LIGHT_TRACE(x?"leaf_data_pause":"leaf_data_resume","\"port\":\""+port+"\"");if(!x){try_service(port);return;}schedule(ev.now()+us(8),[this,port,epoch](){if(leaf_pfc_epoch==epoch){leaf_paused=false;data_port_paused[port]=false;LIGHT_TRACE("leaf_pfc_expire","\"port\":\""+port+"\"");try_service(port);}});});
  if(x)schedule(ev.now()+us(4),[this](){if(nic_pfc)emit_nic_pfc(true,true);});
 }
 void send_nic_pfc(bool x){nic_pfc=x;LIGHT_TRACE(x?"nic_pfc_xoff":"nic_pfc_xon","\"occupancy\":"+to_string(rx_bytes));emit_nic_pfc(x,false);}
 void send_nack(shared_ptr<SimPacket>p){process_nic_control(p->dst,"nack_generate",[this,p](){send_nack_wire(p);});}
void send_nack_wire(shared_ptr<SimPacket>p){nack_events++;if(p->feedback_reason=="none"){p->feedback_reason=p->header?"trim_feedback":"ordinary_gap_nack";p->missing_seq=p->seq;}auto feedback=make_shared<SimPacket>(*p);feedback->rx_unique=false;LIGHT_TRACE("nack_send","\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"direct_reason\":\""+p->feedback_reason+"\",\"missing_seq\":"+to_string(p->missing_seq)+",\"pretrim\":"+(p->pretrim_origin?"true":"false")+",\"lh\":"+(p->last_hop_trim?"true":"false")+",\"rejected_psn\":"+to_string(p->rejected_psn)+",\"rejected_seq\":"+to_string(p->rejected_seq)+",\"ce\":"+(p->ecn?"true":"false")+",\"path\":"+to_string(p->spine));transmit("nic"+to_string(p->dst)+"-leaf"+to_string(leaf_of_nic(p->dst))+"-control",64,[this,feedback](){schedule(ev.now()+timeFromNs(7.8125),[this,feedback](){feedback_to_source_leaf(feedback,[this,feedback](){transmit("leaf"+to_string(leaf_of_nic(feedback->src))+"-nic"+to_string(feedback->src)+"-control",64,[this,feedback](){process_nic_control(feedback->src,"nack_receive",[this,feedback](){mlx_packet_feedback(feedback,true);if(unordered_enabled&&!unordered_translate_nack(feedback))return;fc_nack_received(feedback);if(feedback->spine>=0&&dcqcn_reps(feedback->flow))artifact_reps[feedback->flow]->feedback(feedback->entropy,true,ev.now());bool first=trim_ce_responded.insert(make_pair(feedback->psn,feedback->attempt)).second;bool apply=first&&feedback->ecn;bool overflow=feedback->feedback_reason=="psn_distance_overflow"||feedback->feedback_reason=="shared_rx_resource_exhaustion"||feedback->feedback_reason=="nic_rx_capacity_exhaustion";LIGHT_TRACE("nack_arrive","\"psn\":"+to_string(feedback->psn)+",\"attempt\":"+to_string(feedback->attempt)+",\"direct_reason\":\""+feedback->feedback_reason+"\",\"missing_seq\":"+to_string(feedback->missing_seq)+",\"pretrim\":"+(feedback->pretrim_origin?"true":"false")+",\"lh\":"+(feedback->last_hop_trim?"true":"false")+",\"rejected_psn\":"+to_string(feedback->rejected_psn)+",\"rejected_seq\":"+to_string(feedback->rejected_seq)+",\"ce\":"+(feedback->ecn?"true":"false")+",\"path\":"+to_string(feedback->spine));if(first)mlx_nack_feedback(feedback);if(artifact_qp(feedback->flow)){artifact_nack_feedback(feedback);}else if(common_cc(feedback->flow)){
 auto&cc=*common_cc_states[feedback->flow];uint64_t before=cc.window_bytes();
 bool current=pretrim::nack_can_retire_attempt(flows[feedback->flow].outstanding_psns.count(feedback->psn),feedback->attempt,latest_retrans_attempt[feedback->psn]);
 bool accepted=cc.nack(feedback->psn,feedback->attempt,cc.mtu(),feedback->pretrim_origin,current);
 LIGHT_TRACE("common_nack_cc","\"flow\":\""+flows[feedback->flow].name+"\",\"psn\":"+to_string(feedback->psn)+",\"attempt\":"+to_string(feedback->attempt)+",\"pretrim\":"+(feedback->pretrim_origin?"true":"false")+",\"lh\":"+(feedback->last_hop_trim?"true":"false")+",\"accepted\":"+(accepted?"true":"false")+",\"old_cwnd_bytes\":"+to_string(before)+",\"new_cwnd_bytes\":"+to_string(cc.window_bytes()));
 if(qp_protocol(feedback->flow)=="mprdma"){
 mprdma_states[feedback->flow]->use_external_cwnd(cc.cwnd());
 if(accepted&&overflow)mprdma_states[feedback->flow]->enter_recovery(feedback->missing_seq);
 }
 if(qp_protocol(feedback->flow)=="reps"&&accepted&&!feedback->pretrim_origin)reps_states[feedback->flow]->note_missing_feedback((uint64_t)timeAsUs(ev.now()));
 }else{if(qp_protocol(feedback->flow)=="mprdma"){double old=mprdma_states[feedback->flow]->cwnd();mprdma_states[feedback->flow]->note_trim_congestion(apply);LIGHT_TRACE("mprdma_trim_feedback","\"psn\":"+to_string(feedback->psn)+",\"attempt\":"+to_string(feedback->attempt)+",\"direct_reason\":\""+feedback->feedback_reason+"\",\"old_cwnd_packets\":"+to_string(old)+",\"new_cwnd_packets\":"+to_string(mprdma_states[feedback->flow]->cwnd())+",\"congestion_applied\":"+(apply?"true":"false")+",\"ack_credit_granted\":false");if(overflow){mprdma_states[feedback->flow]->enter_recovery(feedback->missing_seq);LIGHT_TRACE("mprdma_recovery_enter","\"flow\":\""+flows[feedback->flow].name+"\",\"rejected_psn\":"+to_string(feedback->rejected_psn)+",\"missing_psn\":"+to_string(feedback->psn)+",\"missing_seq\":"+to_string(feedback->missing_seq)+",\"snd_una\":"+to_string(mprdma_states[feedback->flow]->snd_una())+",\"snd_nxt\":"+to_string(mprdma_states[feedback->flow]->snd_nxt())+",\"recovery_boundary\":"+to_string(mprdma_states[feedback->flow]->recovery_boundary()));}}if(qp_protocol(feedback->flow)=="reps"&&unordered_enabled&&first&&flows[feedback->flow].outstanding_psns.count(feedback->psn)){unordered_reps_cc[feedback->flow]->loss();reps_states[feedback->flow]->note_missing_feedback((uint64_t)timeAsUs(ev.now()));LIGHT_TRACE("unordered_reps_nack_cc","\"psn\":"+to_string(feedback->psn)+",\"cwnd_packets\":"+to_string(unordered_reps_cc[feedback->flow]->cwnd()));}if(qp_protocol(feedback->flow)=="reps"&&!unordered_enabled){double old=mprdma_states[feedback->flow]->cwnd();mprdma_states[feedback->flow]->note_trim_congestion(apply);if(first)reps_states[feedback->flow]->note_missing_feedback((uint64_t)timeAsUs(ev.now()));LIGHT_TRACE("reps_trim_feedback","\"psn\":"+to_string(feedback->psn)+",\"attempt\":"+to_string(feedback->attempt)+",\"direct_reason\":\""+feedback->feedback_reason+"\",\"old_cwnd_packets\":"+to_string(old)+",\"new_cwnd_packets\":"+to_string(mprdma_states[feedback->flow]->cwnd())+",\"congestion_applied\":"+(apply?"true":"false")+",\"ack_credit_granted\":false,\"freezing\":"+(reps_states[feedback->flow]->freezing()?"true":"false"));}}bool retire=pretrim::nack_can_retire_attempt(flows[feedback->flow].outstanding_psns.count(feedback->psn),feedback->attempt,latest_retrans_attempt[feedback->psn]);LIGHT_TRACE("nack_attempt_guard","\"psn\":"+to_string(feedback->psn)+",\"feedback_attempt\":"+to_string(feedback->attempt)+",\"latest_attempt\":"+to_string(latest_retrans_attempt[feedback->psn])+",\"outstanding\":"+(flows[feedback->flow].outstanding_psns.count(feedback->psn)?"true":"false")+",\"pending\":"+(retrans_pending.count(feedback->psn)?"true":"false")+",\"inflight_before\":"+(retrans_inflight.count(feedback->psn)?"true":"false")+",\"retire_allowed\":"+(retire?"true":"false"));if(retire)retrans_inflight.erase(feedback->psn);request_retransmit(feedback,qp_protocol(feedback->flow)=="mprdma"&&overflow?"mprdma_early_retransmit":feedback->feedback_reason);});});});});});}
 void arm_nack_refresh(shared_ptr<SimPacket>p){if(unordered_enabled){unordered_refresh_nack(p);return;}uint64_t generation=++nack_epoch[p->psn];schedule(ev.now()+us(50),[this,p,generation](){FlowState&f=flows[p->flow];if(nack_epoch[p->psn]==generation&&f.outstanding_psns.count(p->psn)&&!delivered_psn.count(p->psn)){LIGHT_TRACE("nack_refresh","\"psn\":"+to_string(p->psn));send_nack(p);schedule(ev.now()+us(50),[this,p,generation](){if(nack_epoch[p->psn]==generation&&!delivered_psn.count(p->psn)){send_nack(p);arm_nack_refresh(p);}});}});}
 void note_ack_rtt(shared_ptr<SimPacket>p){auto it=packet_first_tx.find(p->psn);if(it==packet_first_tx.end()||p->retransmit)return;FlowState&f=flows[p->flow];double sample=timeAsUs(ev.now()-it->second);double old=f.srtt_us;f.srtt_us=0.875*f.srtt_us+0.125*sample;LIGHT_TRACE("mprdma_rtt_sample","\"psn\":"+to_string(p->psn)+",\"flow\":\""+f.name+"\",\"sample_us\":"+to_string(sample)+",\"old_srtt_us\":"+to_string(old)+",\"new_srtt_us\":"+to_string(f.srtt_us));if(probe_psns.count(p->psn)){probe_acks++;bool was=mprdma_states[p->flow]->path_pruned(p->spine);schedule(ev.now(),[this,p,was](){if(was&&!mprdma_states[p->flow]->path_pruned(p->spine))probe_paths_reenabled++;});}}
 void send_ack(shared_ptr<SimPacket>p){process_nic_control(p->dst,"ack_generate",[this,p](){send_ack_wire(p);});}
 void send_ack_wire(shared_ptr<SimPacket>p){auto ack=make_shared<SimPacket>(*p);if(unordered_enabled){auto&w=*rx_windows[p->flow];ack->cumulative_ack=w.next_expected();ack->sack_base=(p->seq/64)*64;ack->sack_mask=w.sack(ack->sack_base);LIGHT_TRACE("unordered_sack_send","\"flow\":\""+flows[p->flow].name+"\",\"cumulative_ack\":"+to_string(ack->cumulative_ack)+",\"sack_base\":"+to_string(ack->sack_base)+",\"sack_mask\":"+to_string(ack->sack_mask));}LIGHT_TRACE("ack_send","\"psn\":"+to_string(p->psn)+",\"unique\":"+(p->rx_unique?"true":"false")+",\"ce\":"+(p->ecn?"true":"false")+",\"path\":"+to_string(p->spine));transmit("nic"+to_string(p->dst)+"-leaf"+to_string(leaf_of_nic(p->dst))+"-control",64,[this,ack](){if(unordered_enabled&&unordered_test_fault=="ack-blackout"&&ev.now()<us(1000)){LIGHT_TRACE("diagnostic_ack_drop","\"psn\":"+to_string(ack->psn));return;}feedback_to_source_leaf(ack,[this,ack](){transmit("leaf"+to_string(leaf_of_nic(ack->src))+"-nic"+to_string(ack->src)+"-control",64,[this,ack](){process_nic_control(ack->src,"ack_receive",[this,ack](){note_ack_rtt(ack);ack_arrive(ack);mlx_packet_feedback(ack,false);});});});});}
 void send_cnp(shared_ptr<SimPacket>p){process_nic_control(p->dst,"cnp_generate",[this,p](){send_cnp_wire(p);});}
 void send_cnp_wire(shared_ptr<SimPacket>p){
 if(dcqcn_model=="nvidia-barre"){
  if(!mlx_active(p->flow))return;
  auto it=nvidia_last_cnp_wire.find(p->flow);
  if(it!=nvidia_last_cnp_wire.end()&&ev.now()<it->second+timeFromUs(dcqcn_mlx_config.cnp_us)){
   schedule(it->second+timeFromUs(dcqcn_mlx_config.cnp_us),[this,p](){send_cnp_wire(p);});return;
  }
  nvidia_last_cnp_wire[p->flow]=ev.now();
 }
 cnp_events++;LIGHT_TRACE("cnp_send","\"psn\":"+to_string(p->psn));transmit("nic"+to_string(p->dst)+"-leaf"+to_string(leaf_of_nic(p->dst))+"-control",64,[this,p](){feedback_to_source_leaf(p,[this,p](){transmit("leaf"+to_string(leaf_of_nic(p->src))+"-nic"+to_string(p->src)+"-control",64,[this,p](){process_nic_control(p->src,"cnp_receive",[this,p](){FlowState&f=flows[p->flow];cnp_arrive(f,p->psn);});});});});}
 void dcqcn_recovery_tick(int id,uint64_t generation){FlowState&f=flows[id];if(f.cnp_generation!=generation||!dcqcn_states.count(id))return;if(legacy_profile().independent_timers&&f.acked>=f.packets)return;double old=f.current_rate;if(!legacy_profile().independent_timers)dcqcn_states[id]->alpha_timer(false);pretrim::DcqcnRecovery phase=dcqcn_states[id]->recover();f.current_rate=dcqcn_states[id]->current_rate();f.target_rate=dcqcn_states[id]->target_rate();f.alpha=dcqcn_states[id]->alpha();refresh_nic_pacing(f);const char*reason=phase==pretrim::DcqcnRecovery::FAST?"timer_fast_recovery":(phase==pretrim::DcqcnRecovery::ACTIVE?"timer_active_increase":"timer_hyper_increase");rate_changes++;if(!legacy_profile().independent_timers)LIGHT_TRACE("dcqcn_alpha_timer","\"flow\":\""+f.name+"\",\"alpha\":"+to_string(f.alpha));LIGHT_TRACE("rate_change","\"flow\":\""+f.name+"\",\"old_gbps\":"+to_string(old)+",\"new_gbps\":"+to_string(f.current_rate)+",\"target_gbps\":"+to_string(f.target_rate)+",\"reason\":\""+reason+"\"");if(legacy_profile().independent_timers&&f.current_rate>=f.base_rate&&f.low_rate){f.low_rate_total+=ev.now()-f.low_rate_start;f.low_rate=false;}if(f.current_rate+1e-9<f.base_rate||legacy_profile().independent_timers)schedule(ev.now()+us(legacy_profile().recovery_us),[this,id,generation](){dcqcn_recovery_tick(id,generation);});else if(f.low_rate){f.low_rate_total+=ev.now()-f.low_rate_start;f.low_rate=false;LIGHT_TRACE("cc_low_end","\"flow\":\""+f.name+"\"");}}
void cnp_arrive(FlowState&f,uint64_t psn){LIGHT_TRACE("cnp_arrive","\"psn\":"+to_string(psn)+",\"flow\":\""+f.name+"\"");int id=&f-&flows[0];if(dcqcn_mlx_states.count(id)){mlx_cnp(id);return;}if(legacy_profile().independent_timers){legacy_timer_cnp(id);return;}double old=f.current_rate;if(dcqcn_states.count(id)){dcqcn_states[id]->on_cnp();f.current_rate=dcqcn_states[id]->current_rate();f.target_rate=dcqcn_states[id]->target_rate();f.alpha=dcqcn_states[id]->alpha();}else{f.alpha=(15.0/16.0)*f.alpha+1.0/16.0;f.target_rate=f.current_rate;f.current_rate=max(1.0,f.current_rate*(1.0-f.alpha/2.0));}if(f.current_rate<f.base_rate&&!f.low_rate){f.low_rate=true;f.low_rate_start=ev.now();LIGHT_TRACE("cc_low_start","\"flow\":\""+f.name+"\"");}rate_changes++;LIGHT_TRACE("rate_change","\"flow\":\""+f.name+"\",\"old_gbps\":"+to_string(old)+",\"new_gbps\":"+to_string(f.current_rate)+",\"target_gbps\":"+to_string(f.target_rate)+",\"reason\":\"cnp_cut_rate\"");LIGHT_TRACE("cnp_pacing_state","\"flow\":\""+f.name+"\",\"old_rate_gbps\":"+to_string(old)+",\"new_rate_gbps\":"+to_string(f.current_rate)+",\"alpha\":"+to_string(f.alpha)+",\"next_pace_us\":"+to_string(timeAsUs(f.next_pace)));refresh_nic_pacing(f);uint64_t generation=++f.cnp_generation;schedule(ev.now()+us(legacy_profile().recovery_us),[this,id,generation](){dcqcn_recovery_tick(id,generation);});}
 void schedule_finite_rx_ready(int flow,const vector<pretrim::RejectedPacket>&ready){
  for(auto&item:ready){FlowState&f=flows[flow];if(!f.outstanding_psns.count(item.psn))continue;auto original=original_packets.find(make_pair(flow,item.sequence));if(original==original_packets.end()||original->second->psn!=item.psn)continue;LIGHT_TRACE("finite_rx_retry_eligible","\"flow\":\""+f.name+"\",\"psn\":"+to_string(item.psn)+",\"seq\":"+to_string(item.sequence)+",\"rejected_attempt\":"+to_string(item.attempt)+",\"cause\":\"cumulative_ack_window_advance\"");request_retransmit(original->second,"finite_rx_rejected_retry");}
 }
 void finite_rx_ack_arrive(shared_ptr<SimPacket>p){auto it=finite_rx_recovery.find(p->flow);if(it==finite_rx_recovery.end())return;it->second->note_acked(p->psn);schedule_finite_rx_ready(p->flow,it->second->advance_cumulative_ack(p->cumulative_ack));}
 void dcqcn_byte_ack(shared_ptr<SimPacket>p){finite_rx_ack_arrive(p);int id=p->flow;if(!dcqcn_states.count(id)||!dcqcn_states[id]->note_acked_bytes(p->payload))return;FlowState&f=flows[id];double old=f.current_rate;pretrim::DcqcnRecovery phase=dcqcn_states[id]->recover();f.current_rate=dcqcn_states[id]->current_rate();f.target_rate=dcqcn_states[id]->target_rate();refresh_nic_pacing(f);const char*reason=phase==pretrim::DcqcnRecovery::FAST?"byte_fast_recovery":(phase==pretrim::DcqcnRecovery::ACTIVE?"byte_active_increase":"byte_hyper_increase");rate_changes++;LIGHT_TRACE("rate_change","\"flow\":\""+f.name+"\",\"old_gbps\":"+to_string(old)+",\"new_gbps\":"+to_string(f.current_rate)+",\"target_gbps\":"+to_string(f.target_rate)+",\"reason\":\""+reason+"\"");}
 void ack_arrive(shared_ptr<SimPacket>p){fc_ack_received(p);if(unordered_enabled){unordered_ack_arrive(p);return;}ack_arrive_one(p);}
 void ack_arrive_one(shared_ptr<SimPacket>p){FlowState&f=flows[p->flow];LIGHT_TRACE("ack_arrive","\"psn\":"+to_string(p->psn)+",\"flow\":\""+f.name+"\",\"unique_receiver_admission\":"+(p->rx_unique?"true":"false")+",\"cumulative_ack\":"+to_string(p->cumulative_ack)+",\"ce\":"+(p->ecn?"true":"false")+",\"path\":"+to_string(p->spine));if(f.outstanding_psns.erase(p->psn)){fc_confirmed(p->flow,p->psn);bool was_recovery=qp_protocol(p->flow)=="mprdma"&&mprdma_states[p->flow]->recovery_active();dcqcn_byte_ack(p);if(qp_protocol(p->flow)=="mprdma"&&!unordered_enabled){double old=mprdma_states[p->flow]->cwnd();mprdma_states[p->flow]->note_data_ack(p->seq,p->ecn,p->spine,p->retransmit,p->cumulative_ack);LIGHT_TRACE("mprdma_ack_update","\"psn\":"+to_string(p->psn)+",\"old_cwnd_packets\":"+to_string(old)+",\"new_cwnd_packets\":"+to_string(mprdma_states[p->flow]->cwnd())+",\"ack_credit\":"+to_string(mprdma_states[p->flow]->ack_credit())+",\"snd_una\":"+to_string(mprdma_states[p->flow]->snd_una())+",\"snd_nxt\":"+to_string(mprdma_states[p->flow]->snd_nxt())+",\"inflate\":"+to_string(mprdma_states[p->flow]->inflate())+",\"available_window_packets\":"+to_string(mprdma_states[p->flow]->available_window())+",\"path_pruned\":"+(mprdma_states[p->flow]->path_pruned(p->spine)?"true":"false")+",\"feedback_arrived\":true");}else if(qp_protocol(p->flow)=="reps"&&!unordered_enabled){double reps_old=mprdma_states[p->flow]->cwnd();mprdma_states[p->flow]->note_data_ack(p->seq,p->ecn,p->spine,p->retransmit,p->cumulative_ack);LIGHT_TRACE("reps_mprdma_cc_update","\"psn\":"+to_string(p->psn)+",\"old_cwnd_packets\":"+to_string(reps_old)+",\"new_cwnd_packets\":"+to_string(mprdma_states[p->flow]->cwnd())+",\"ack_credit\":"+to_string(mprdma_states[p->flow]->ack_credit()));if(p->spine>=0)reps_states[p->flow]->note_data_ack(p->spine,p->ecn,(uint64_t)timeAsUs(ev.now()));LIGHT_TRACE("reps_data_feedback","\"psn\":"+to_string(p->psn)+",\"path\":"+to_string(p->spine)+",\"ce\":"+(p->ecn?"true":"false")+",\"cached_paths\":"+to_string(reps_states[p->flow]->cached()));}else if(p->spine>=0&&qp_protocol(p->flow)=="glb"){glb_states[p->flow]->observe(p->spine,p->path_quality,(uint64_t)timeAsUs(ev.now()));LIGHT_TRACE("glb_profile_feedback","\"psn\":"+to_string(p->psn)+",\"path\":"+to_string(p->spine)+",\"quality\":"+to_string(p->path_quality));}if(was_recovery&&!mprdma_states[p->flow]->recovery_active())LIGHT_TRACE("mprdma_recovery_exit","\"flow\":\""+f.name+"\",\"snd_una\":"+to_string(mprdma_states[p->flow]->snd_una())+",\"recovery_boundary\":"+to_string(mprdma_states[p->flow]->recovery_boundary()));++rto_epoch[p->psn];++retrans_epoch[p->psn];retrans_pending.erase(p->psn);retrans_inflight.erase(p->psn);f.outstanding_bytes-=p->payload;f.acked_payload_bytes+=p->payload;if(qp_protocol(p->flow)=="mprdma"&&!unordered_enabled&&mprdma_states[p->flow]->recovery_active()){uint64_t seq;if(mprdma_states[p->flow]->next_retransmission(seq)){auto it=original_packets.find(make_pair(p->flow,seq));if(it!=original_packets.end()){LIGHT_TRACE("mprdma_recovery_advance","\"flow\":\""+f.name+"\",\"ack_psn\":"+to_string(p->psn)+",\"retransmit_psn\":"+to_string(it->second->psn)+",\"retransmit_seq\":"+to_string(seq));request_retransmit(it->second,"mprdma_ack_clock_recovery");}}}if(f.window_blocked&&pretrim::sender_cap_reopened(f.outstanding_bytes,diagnostic_sender_window_psn,PAYLOAD)){f.window_block_total+=ev.now()-f.window_block_start;f.window_blocked=false;LIGHT_TRACE("window_block_end","\"flow\":\""+f.name+"\"");}f.acked++;LIGHT_TRACE("flow_progress","\"flow\":\""+f.name+"\",\"remaining_bytes\":"+to_string(f.total_payload_bytes-f.acked_payload_bytes)+",\"outstanding_bytes\":"+to_string(f.outstanding_bytes));if(f.acked==f.packets){f.finish=ev.now();if(f.low_rate){f.low_rate_total+=ev.now()-f.low_rate_start;f.low_rate=false;LIGHT_TRACE("cc_low_end","\"flow\":\""+f.name+"\"");}if(f.window_blocked){f.window_block_total+=ev.now()-f.window_block_start;f.window_blocked=false;LIGHT_TRACE("window_block_end","\"flow\":\""+f.name+"\"");}LIGHT_TRACE("flow_complete","\"flow\":\""+f.name+"\",\"fct_us\":"+to_string(timeAsUs(f.finish-f.start)));jct_flow_complete(f);}else schedule(ev.now(),[this,&f](){send_next(&f,0);});}}
 void arm_rto(shared_ptr<SimPacket>p){p->tx_time_ps=ev.now();if(unordered_enabled){unordered_arm_rto(p);return;}uint64_t generation=++rto_epoch[p->psn];simtime_picosec deadline=ev.now()+us(transport_rto_us());LIGHT_TRACE("rto_arm","\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"generation\":"+to_string(generation)+",\"deadline_us\":"+to_string(timeAsUs(deadline)));schedule(deadline,[this,p,generation](){FlowState&f=flows[p->flow];bool current=rto_epoch[p->psn]==generation;bool outstanding=f.outstanding_psns.count(p->psn);LIGHT_TRACE("rto_check","\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"generation\":"+to_string(generation)+",\"current_generation\":"+to_string(rto_epoch[p->psn])+",\"outstanding\":"+(outstanding?"true":"false")+",\"fires\":"+(current&&outstanding?"true":"false"));if(current&&outstanding){rto_events++;role_rto[flow_role_name(f.role)]++;retrans_inflight.erase(p->psn);if(qp_protocol(p->flow)=="reps"){reps_states[p->flow]->note_failure_detection((uint64_t)timeAsUs(ev.now()));LIGHT_TRACE("reps_failure_detection","\"psn\":"+to_string(p->psn)+",\"source\":\"timeout\",\"freezing\":true");}LIGHT_TRACE("rto","\"psn\":"+to_string(p->psn)+",\"generation\":"+to_string(generation)+",\"flow_role\":\""+flow_role_name(f.role)+"\"");request_retransmit(p,"rto");}});}
 void mprdma_burst_tick(int flow,uint64_t generation){if(recovery_burst_epoch[flow]!=generation||!mprdma_states[flow]->recovery_active())return;for(int i=0;i<2;i++){uint64_t seq;if(!mprdma_states[flow]->next_retransmission(seq))break;auto it=original_packets.find(make_pair(flow,seq));if(it!=original_packets.end()){LIGHT_TRACE("mprdma_burst_timer","\"flow\":\""+flows[flow].name+"\",\"retransmit_psn\":"+to_string(it->second->psn)+",\"retransmit_seq\":"+to_string(seq)+",\"interval_us\":2.5");request_retransmit(it->second,"mprdma_burst_timer");}}if(mprdma_states[flow]->recovery_active())schedule(ev.now()+timeFromNs(2500),[this,flow,generation](){mprdma_burst_tick(flow,generation);});}
 void arm_mprdma_burst(int flow){uint64_t generation=++recovery_burst_epoch[flow];schedule(ev.now()+timeFromNs(2500),[this,flow,generation](){mprdma_burst_tick(flow,generation);});}
 void request_retransmit(shared_ptr<SimPacket>o,const string&reason){
  FlowState&f=flows[o->flow];retransmit_requests++;
  if(pretrim_fc_enabled&&f.outstanding_psns.count(o->psn)){
   auto it=fc_domains.find(fc_key(o->flow));
   if(it!=fc_domains.end()&&!it->second.normal())it->second.missing.insert(o->psn);
  }
  // Receiver overflow information becomes sender state only here, after the
  // NACK has traversed the reverse network and invoked this source callback.
  // Attempt qualification prevents a delayed NACK from retiring a newer
  // retransmission that happens to carry the same PSN.
  if(o->rejected_psn&&latest_retrans_attempt[o->rejected_psn]==o->rejected_attempt&&retrans_inflight.erase(o->rejected_psn))
   LIGHT_TRACE("sender_attempt_rejected","\"rejected_psn\":"+to_string(o->rejected_psn)+",\"rejected_attempt\":"+to_string(o->rejected_attempt)+",\"cause\":\"network_overflow_feedback\"");
  if(o->rejected_psn&&latest_retrans_attempt[o->rejected_psn]==o->rejected_attempt&&finite_rx_recovery.count(o->flow)){
   auto&recovery=*finite_rx_recovery[o->flow];recovery.note_rejected_feedback(o->rejected_psn,o->rejected_seq,o->rejected_attempt);LIGHT_TRACE("finite_rx_rejection_feedback_arrive","\"flow\":\""+f.name+"\",\"rejected_psn\":"+to_string(o->rejected_psn)+",\"rejected_seq\":"+to_string(o->rejected_seq)+",\"rejected_attempt\":"+to_string(o->rejected_attempt)+",\"missing_psn\":"+to_string(o->psn));schedule_finite_rx_ready(o->flow,recovery.advance_cumulative_ack(recovery.cumulative_ack()));
  }
  if(!f.outstanding_psns.count(o->psn)){retransmit_coalesced++;LIGHT_TRACE("retransmit_coalesced","\"psn\":"+to_string(o->psn)+",\"reason\":\"acked\"");return;}
  if(retrans_pending.count(o->psn)||retrans_inflight.count(o->psn)){retransmit_coalesced++;LIGHT_TRACE("retransmit_coalesced","\"psn\":"+to_string(o->psn)+",\"reason\":\""+reason+"\",\"feedback_attempt\":"+to_string(o->attempt)+",\"latest_attempt\":"+to_string(latest_retrans_attempt[o->psn]));if(reason=="mprdma_early_retransmit")arm_mprdma_burst(o->flow);return;}
  auto p=make_shared<SimPacket>(*o);p->header=false;p->pretrim_origin=false;p->last_hop_trim=false;p->memory=p->wire=p->payload+HEADER_WIRE;p->retransmit=true;p->attempt=latest_retrans_attempt[o->psn]+1;p->feedback_reason=reason;p->ecn=false;p->native_ce=false;p->induced_ce=false;p->rx_unique=false;latest_retrans_attempt[p->psn]=p->attempt;string source;p->spine=choose_protocol_path(&f,p->seq,true,source);if(p->spine>=0&&(artifact_qp(p->flow)||dcqcn_reps(p->flow)))p->entropy=artifact_last_entropy[p->flow];p->ingress=local_to_leaf(*p)?nic_offset(p->src):p->spine;retrans_pending.insert(p->psn);uint64_t generation=++retrans_epoch[p->psn];LIGHT_TRACE("protocol_path_select","\"flow\":\""+f.name+"\",\"psn\":"+to_string(p->psn)+",\"path\":"+to_string(p->spine)+",\"source\":\""+source+"\",\"retransmit\":true");LIGHT_TRACE("retransmit","\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"direct_reason\":\""+reason+"\"");paced_send(p,true,generation);if(reason=="mprdma_early_retransmit")arm_mprdma_burst(o->flow);
 }
 void deliver_host(shared_ptr<SimPacket>p){if(unordered_enabled&&unordered_diagnostic_data(p))return;
  string port="leaf"+to_string(leaf_of_nic(p->dst))+"-nic"+to_string(p->dst);simtime_picosec enqueued=ev.now();
  switch_packet_transmit(p,port,destination_ingress(p),[this,p](){endpoint_receive(p);},packet_hop_start(p,port,enqueued));
 }
 void emit_budget_status(){set<string>names;for(uint32_t i=0;i<leaf_count;i++)names.insert("leaf"+to_string(i));for(uint32_t i=0;i<spine_count;i++)names.insert("spine"+to_string(i));for(auto&owner:names){uint64_t assigned=mmu_ports(owner)*8*KiB+mmu_ports(owner)*study_headroom_bytes+256*KiB+mmu_shared_capacity(owner);LIGHT_TRACE("switch_budget","\"switch\":\""+owner+"\",\"total\":"+to_string(mmu_total(owner))+",\"ingress_reserve\":"+to_string(mmu_ports(owner)*8*KiB)+",\"headroom\":"+to_string(mmu_ports(owner)*study_headroom_bytes)+",\"control_reserved\":"+to_string(256*KiB)+",\"data_shared\":"+to_string(mmu_shared_capacity(owner))+",\"unassigned\":"+to_string(mmu_total(owner)-assigned)+",\"peak\":"+to_string(switch_mmu_peak[owner]));for(auto&item:switch_pgs[owner])LIGHT_TRACE("pg_budget","\"switch\":\""+owner+"\",\"ingress\":"+to_string(item.first)+",\"headroom_peak\":"+to_string(item.second.headroom_peak)+",\"headroom_used\":"+to_string(item.second.headroom_used)+",\"headroom_remaining\":"+to_string(study_headroom_bytes-item.second.headroom_used));}bool reliable=true;for(auto&f:flows)if(f.acked!=f.packets||!f.outstanding_psns.empty())reliable=false;bool delivered_ok=receiver_unique_admitted==offered&&application_available==offered&&rx_metadata_budget.used()==0;bool receiver_capacity_drained=true;for(auto&cap:endpoint_payload_capacity)if(cap.second->used()!=0)receiver_capacity_drained=false;bool control_processing_drained=control_process_enqueued==control_process_completed;bool drained=queued_frames==0&&inflight_frames==0&&physical==0&&rx_bytes==0&&receiver_capacity_drained&&control_processing_drained;bool valid=rx_accounting_violations==0&&mmu_budget_violations==0&&headroom_violations==0&&serializer_overlap_violations==0&&paused_tx_start_violations==0&&reliable&&delivered_ok&&drained;LIGHT_TRACE("budget_status","\"mmu_budget_violations\":"+to_string(mmu_budget_violations)+",\"admission_drops\":"+to_string(admission_drops)+",\"headroom_allocations\":"+to_string(headroom_allocations)+",\"headroom_violations\":"+to_string(headroom_violations)+",\"max_pg_headroom_used\":"+to_string(max_pg_headroom_used)+",\"serializer_overlap_violations\":"+to_string(serializer_overlap_violations)+",\"paused_tx_start_violations\":"+to_string(paused_tx_start_violations)+",\"queued_frames_final\":"+to_string(queued_frames)+",\"inflight_frames_final\":"+to_string(inflight_frames)+",\"reliable_delivery\":"+(reliable?"true":"false")+",\"receiver_delivery_valid\":"+(delivered_ok?"true":"false")+",\"final_drained\":"+(drained?"true":"false")+",\"receiver_capacity_drained\":"+(receiver_capacity_drained?"true":"false")+",\"control_processing_drained\":"+(control_processing_drained?"true":"false")+",\"run_valid\":"+(valid?"true":"false"));}
 void summary(){unsigned inc=0;double v=0,r=0,cct=0,bgfct=0,competition=0,low_rate_total_us=0,window_block_total_us=0;uint64_t maxout=0,outstanding=0,control_final=0,max_leaf_mmu=physical_peak,max_spine_mmu=0,reps_cache_reuse=0,reps_random_exploration=0,reps_timeout_freezes=0,reps_trim_freezes=0;simtime_picosec fabric_pause_total=0;for(auto&f:flows){if(f.acked<f.packets)inc++;maxout=max(maxout,f.max_outstanding_bytes);outstanding+=f.outstanding_psns.size();low_rate_total_us+=timeAsUs(f.low_rate_total);window_block_total_us+=timeAsUs(f.window_block_total);if(f.name=="victim")v=timeAsUs(f.finish-f.start);if(f.name=="reference")r=timeAsUs(f.finish-f.start);if(f.role==ROLE_HEALTHY&&f.finish&&!jct_mode)cct=max(cct,timeAsUs(f.finish-us(100)));if(f.role==ROLE_BACKGROUND&&f.finish)bgfct=max(bgfct,timeAsUs(f.finish-us(20)));if(f.name.find("competition-")==0&&f.finish)competition=max(competition,timeAsUs(f.finish-f.start));}for(auto&state:reps_states)if(state.second){reps_cache_reuse+=state.second->cache_reuse_selections();reps_random_exploration+=state.second->random_exploration_selections();reps_timeout_freezes+=state.second->timeout_freeze_entries();reps_trim_freezes+=state.second->trim_freeze_entries();}if(artifact_lb_enabled)for(auto&item:artifact_reps)if(qp_protocol(item.first)=="reps"){reps_cache_reuse+=item.second->reuse;reps_random_exploration+=item.second->random;reps_timeout_freezes+=item.second->freeze_entries;}for(auto&x:control_queued)control_final+=x.second;for(auto&x:port_pause_total)fabric_pause_total+=x.second;for(auto&x:switch_mmu_peak){if(x.first.find("leaf")==0)max_leaf_mmu=max(max_leaf_mmu,x.second);else max_spine_mmu=max(max_spine_mmu,x.second);}string z="\"group\":\""+group+"\",\"protocol\":\""+protocol+"\",\"cc\":\""+cc+"\",\"trim_ce\":\""+trim_ce+"\",\"offered_bytes\":"+to_string(offered)+",\"delivered_unique_bytes\":"+to_string(delivered)+",\"receiver_unique_admitted_bytes\":"+to_string(receiver_unique_admitted)+",\"application_available_bytes\":"+to_string(application_available)+",\"rx_metadata_entries_final\":"+to_string(rx_metadata_budget.used())+",\"physical_bytes_final\":"+to_string(physical)+",\"leaf_data_bytes_final\":"+to_string(leaf_data_bytes)+",\"rx_queue_bytes_final\":"+to_string(rx_bytes)+",\"control_queue_bytes_final\":"+to_string(control_final)+",\"outstanding_psns_final\":"+to_string(outstanding)+",\"pending_retransmissions_final\":"+to_string(retrans_pending.size())+",\"inflight_retransmissions_final\":"+to_string(retrans_inflight.size())+",\"trimmed_packets\":"+to_string(trim_count)+",\"unique_trimmed_psns\":"+to_string(unique_trimmed.size())+",\"duplicate_trims\":"+to_string(trim_count-unique_trimmed.size())+",\"retransmit_bytes\":"+to_string(retransmit_bytes)+",\"retransmit_requests\":"+to_string(retransmit_requests)+",\"retransmit_requests_coalesced\":"+to_string(retransmit_coalesced)+",\"retransmit_cancelled\":"+to_string(retransmit_cancelled)+",\"duplicate_full_arrivals\":"+to_string(duplicate_full_arrivals)+",\"nack_events\":"+to_string(nack_events)+",\"rto_events\":"+to_string(rto_events)+",\"ecn_marks\":"+to_string(ecn_marks)+",\"cnp_events\":"+to_string(cnp_events)+",\"rate_changes\":"+to_string(rate_changes)+",\"low_rate_total_us\":"+to_string(low_rate_total_us)+",\"window_block_total_us\":"+to_string(window_block_total_us)+",\"window_block_events\":"+to_string(window_block_events)+",\"fabric_pfc_events\":"+to_string(pfc_events)+",\"fabric_pfc_refresh_frames\":"+to_string(pfc_refresh_frames)+",\"fabric_pfc_affected_ports\":"+to_string(pfc_affected_ports.size())+",\"fabric_first_xoff_us\":"+to_string(first_fabric_xoff?timeAsUs(first_fabric_xoff):-1.0)+",\"fabric_pause_total_us\":"+to_string(timeAsUs(fabric_pause_total))+",\"leaf_mmu_peak_bytes\":"+to_string(max_leaf_mmu)+",\"spine_mmu_peak_bytes\":"+to_string(max_spine_mmu)+",\"mmu_budget_violations\":"+to_string(mmu_budget_violations)+",\"control_pool_capacity_bytes\":"+to_string(256*KiB)+",\"control_reserved_bytes_per_switch\":"+to_string(256*KiB)+",\"max_switch_queue_bytes\":"+to_string(max_switch_queue)+",\"competition_cct_us\":"+to_string(competition)+",\"control_queue_peak_bytes\":"+to_string(control_peak)+",\"control_drops\":"+to_string(control_drops)+",\"rx_capacity_rejections\":"+to_string(rx_capacity_rejections)+",\"control_process_enqueued\":"+to_string(control_process_enqueued)+",\"control_process_completed\":"+to_string(control_process_completed)+",\"control_process_dropped\":"+to_string(control_process_dropped)+",\"control_process_peak\":"+to_string(control_process_peak)+",\"control_wait_ns_total\":"+to_string((double)control_wait_ns_total)+",\"reorder_peak_entries\":"+to_string(reorder_peak)+",\"reorder_entries_final\":"+to_string(rx_metadata_budget.used())+",\"reorder_overflows\":"+to_string(reorder_overflows)+",\"incomplete_flows\":"+to_string(inc)+",\"max_outstanding_bytes\":"+to_string(maxout)+",\"background_fct_us\":"+to_string(bgfct)+",\"victim_fct_us\":"+to_string(v)+",\"reference_fct_us\":"+to_string(r)+",\"healthy_cct_us\":"+to_string(cct)+",\"paused_gate_q0_bytes\":"+to_string(gate_q0==UINT64_MAX?0:gate_q0)+",\"paused_gate_bound_base_bytes\":"+to_string(gate_q0==UINT64_MAX?0:max<uint64_t>(gate_q0,trim_threshold_bytes))+",\"paused_gate_overshoot_bytes\":"+to_string(gate_q0==UINT64_MAX?0:(gate_max_data>max<uint64_t>(gate_q0,trim_threshold_bytes)?gate_max_data-max<uint64_t>(gate_q0,trim_threshold_bytes):0))+",\"paused_gate_header_peak_bytes\":"+to_string(header_physical_peak)+",\"paused_gate_other_bytes\":"+to_string(gate_other_bytes)+",\"paused_gate_dynamic_xoff_bytes\":"+to_string(gate_xoff)+",\"reps_cache_reuse_selections\":"+to_string(reps_cache_reuse)+",\"reps_random_exploration_selections\":"+to_string(reps_random_exploration)+",\"reps_timeout_freeze_entries\":"+to_string(reps_timeout_freezes)+",\"reps_trim_freeze_entries\":"+to_string(reps_trim_freezes)+",\"min_xoff_margin_bytes\":"+to_string(min_margin==INT64_MAX?0:min_margin);LIGHT_TRACE("summary",z);}
 void emit_jct_summary(){if(!jct_mode)return;string list="[";for(size_t i=0;i<round_cct_us.size();i++){if(i)list+=",";list+=to_string(round_cct_us[i]);}list+="]";simtime_picosec background_finish=0;for(auto&f:flows)if(f.role==ROLE_BACKGROUND)background_finish=max(background_finish,f.finish);simtime_picosec all_finish=max(jct_finish,background_finish),first_start=background_finish?us(20):jct_start;LIGHT_TRACE("jct_summary","\"completed_rounds\":"+to_string(round_cct_us.size())+",\"compute_intervals\":19,\"compute_us\":50,\"qp_policy\":\"fresh_per_round_cc_reset_global_psn\",\"round_cct_us\":"+list+",\"job_start_us\":"+to_string(timeAsUs(jct_start))+",\"healthy_job_complete_us\":"+to_string(timeAsUs(jct_finish))+",\"background_start_us\":"+to_string(background_finish?20.0:0.0)+",\"background_complete_us\":"+to_string(timeAsUs(background_finish))+",\"all_business_complete_us\":"+to_string(timeAsUs(all_finish))+",\"business_makespan_us\":"+to_string(timeAsUs(all_finish-first_start))+",\"healthy_jct_us\":"+to_string(jct_finish?timeAsUs(jct_finish-jct_start):0));}
 void emit_retransmit_breakdown(){for(auto&item:retransmit_cause_bytes)LIGHT_TRACE("retransmit_breakdown","\"flow_role\":\""+item.first.first+"\",\"direct_reason\":\""+item.first.second+"\",\"bytes\":"+to_string(item.second)+",\"packets\":"+to_string(retransmit_cause_packets[item.first]));}
 void emit_role_summary(){map<string,uint64_t>original,retrans;map<string,double>completion;for(auto&f:flows){string role=flow_role_name(f.role);original[role]+=f.total_payload_bytes;if(f.finish)completion[role]=max(completion[role],timeAsUs(f.finish-f.start));}for(auto&item:retransmit_cause_bytes)retrans[item.first.first]+=item.second;for(auto&item:original){string role=item.first;LIGHT_TRACE("role_summary","\"flow_role\":\""+role+"\",\"original_bytes\":"+to_string(item.second)+",\"retransmit_bytes\":"+to_string(retrans[role])+",\"trim_packets\":"+to_string(role_trim[role])+",\"duplicate_trim_packets\":"+to_string(role_duplicate_trim[role])+",\"distance_overflows\":"+to_string(role_distance_overflow[role])+",\"resource_overflows\":"+to_string(role_resource_overflow[role])+",\"capacity_overflows\":"+to_string(role_capacity_overflow[role])+",\"rto_events\":"+to_string(role_rto[role])+",\"completion_us\":"+to_string(completion[role]));}}
 void emit_probe_summary(){LIGHT_TRACE("mprdma_probe_summary","\"check_events\":"+to_string(probe_check_events)+",\"credit_eligible\":"+to_string(probe_credit_eligible)+",\"rtt_filtered\":"+to_string(probe_rtt_filtered)+",\"random_samples\":"+to_string(probe_random_samples)+",\"sample_successes\":"+to_string(probe_sample_successes)+",\"probe_tx_start\":"+to_string(probe_tx_start)+",\"probe_acks\":"+to_string(probe_acks)+",\"paths_reenabled\":"+to_string(probe_paths_reenabled));}
 void emit_pause_summary(){simtime_picosec last_hop=0,fabric=0,source=0;uint64_t last_links=0,fabric_links=0,source_links=0;for(auto&item:port_pause_total){const string&port=item.first;if(!item.second)continue;if(port.find("leaf")==0&&port.find("-nic")!=string::npos){last_hop+=item.second;last_links++;}else if(port.find("nic")==0){source+=item.second;source_links++;}else{fabric+=item.second;fabric_links++;}}LIGHT_TRACE("pause_summary","\"nic_last_hop_pause_link_us\":"+to_string(timeAsUs(last_hop))+",\"nic_last_hop_affected_links\":"+to_string(last_links)+",\"fabric_pause_link_us\":"+to_string(timeAsUs(fabric))+",\"fabric_affected_links\":"+to_string(fabric_links)+",\"source_nic_pause_link_us\":"+to_string(timeAsUs(source))+",\"source_nic_affected_links\":"+to_string(source_links)+",\"all_network_pause_link_us\":"+to_string(timeAsUs(last_hop+fabric+source)));}
public:
 void set_host_consume(double rate,bool omit){fault_consume_gbps=rate;omit_mmu_samples=omit;LIGHT_TRACE("host_consume_config","\"entry_version\":\"queue-fixed-v7g-host-consume-rate-v1\",\"normal_consume_gbps\":400,\"fault_consume_gbps\":"+to_string(rate)+",\"omit_mmu_samples\":"+(omit?"true":"false")+",\"service_unit\":\"packet_memory_bytes\",\"boundary\":\"in_service_frame_completes_at_start_rate\"");}
 Experiment(EventList&e,string g,int s,string sc,string c,string tc):ev(e),group(g),scenario(sc=="pfc_chain_probe"?"path_compete_shared":sc),cc(c),trim_ce(tc),trim_mode("pre"),pretrim_gate("paused"),trim_scope("target_leaf"),seed(s),pretrim(true),late_trim(false),paused_gate(true),fault(true){}
 ~Experiment(){emit_budget_status();}
 void configure(bool enabled,const string&rx_mode){pretrim=enabled;late_trim=false;paused_gate=true;trim_mode=tail_enabled()?"tail":enabled?"pre":"off";pretrim_gate=tail_enabled()?"always":"paused";trim_scope=tail_enabled()?"all_switch_egresses":"target_leaf";if(rx_mode!="auto")fault=rx_mode=="pause";}
 void set_topology(const string&value){topology_profile=value;if(value=="leaf8x16"){leaf_count=8;spine_count=8;nics_per_leaf=16;nic_count=128;leaf_physical_ports=24;spine_physical_ports=8;}else{leaf_count=4;spine_count=8;nics_per_leaf=8;nic_count=32;leaf_physical_ports=16;spine_physical_ports=4;}}
 void set_lb(const string&value){lb=value;}
 void set_protocol(const string&value){protocol=value;}
 void set_feedback_contract(const string&reliable,const string&feedback){reliable_transport=reliable;trim_feedback=feedback;}
 void set_compact(bool value){compact_trace=value;}
 void set_metrics_only(bool value){metrics_only=value;}
 void set_experiment_params(uint32_t pause_us,uint64_t threshold,uint64_t leaf_total,uint64_t spine_total){pause_duration_us=pause_us;trim_threshold_bytes=threshold;leaf_total_bytes=leaf_total;spine_total_bytes=spine_total;}
 void set_ecn(uint64_t leaf_min,uint64_t leaf_max,uint64_t spine_min,uint64_t spine_max,double pmax,uint64_t random_seed){leaf_ecn_kmin=leaf_min;leaf_ecn_kmax=leaf_max;spine_ecn_kmin=spine_min;spine_ecn_kmax=spine_max;ecn_pmax=pmax;ecn_seed=random_seed;}
 void set_fault_start(uint32_t value){fault_start_us=value;}
 void set_healthy_start(uint32_t value){healthy_start_us=value;}
 void set_trim_induced_ce(bool value){trim_induced_ce=value;}
 void set_pause_nics(const vector<int>&value){pause_nics=value;}
 void set_pause_offsets(const vector<uint32_t>&value){pause_offsets_us=value;}
 void set_link_fault(const string&port,uint32_t down_at,uint32_t up_at,uint32_t notify_delay){fault_port=port;link_down_us=down_at;link_up_us=up_at;link_notify_delay_us=notify_delay;}
 void set_rx_window(uint64_t value){rx_window_psn=value;}
 void set_rx_metadata_scope(bool per_nic){rx_metadata_budget.set_per_nic(per_nic);}
 void set_receiver_hardware(uint64_t shared_entries,uint64_t capacity_kib,uint32_t queue_packets,uint32_t servers,double service_ns){rx_shared_entries=shared_entries;nic_rx_capacity_bytes=capacity_kib*KiB;control_queue_packets=queue_packets;control_servers=servers;control_service_ns=service_ns;}
 void set_mprdma_probe_probability(double value){mprdma_probe_probability=value;}
 void set_reps_trim_freezing(bool value){reps_trim_freezing_extension=value;}
 void set_background(uint32_t senders,uint64_t bytes,double source_rate){background_senders=senders;background_packets=bytes/4096;background_source_rate=source_rate;}
 void set_gate_probe_active_spines(uint32_t value){gate_probe_active_spines=value;}
 void set_traffic_csv(const string&path){traffic_csv=path;}
 void load_traffic_csv(){
  ifstream input(traffic_csv);if(!input)throw runtime_error("cannot open traffic CSV");
  string line;getline(input,line);if(!line.empty()&&line.back()=='\r')line.pop_back();
  const string base_header="flow,role,communication_group,src,dst,spine,payload_bytes,start_us,qp_wire_pacing_gbps";
  bool per_qp_initial=line==base_header+",qp_initial_gbps";
  if(line!=base_header&&!per_qp_initial)throw runtime_error("invalid traffic CSV header");
  if(per_qp_initial&&dcqcn_model!="nvidia-barre")throw runtime_error("per-QP initial rate requires nvidia-barre");
  set<string> names;while(getline(input,line)){
   if(!line.empty()&&line.back()=='\r')line.pop_back();if(line.empty())continue;
   stringstream row(line);vector<string> c;string field;while(getline(row,field,','))c.push_back(field);
   if(c.size()!=(per_qp_initial?10:9))throw runtime_error("invalid traffic CSV row");
   int src=stoi(c[3]),dst=stoi(c[4]),spine=stoi(c[5]);uint64_t bytes=stoull(c[6]);double start=stod(c[7]),rate=stod(c[8]);
   if(src<0||dst<0||src>=(int)nic_count||dst>=(int)nic_count||src==dst||spine!=ecmp(src,dst)||!bytes||start<0||rate<=0||!names.insert(c[0]).second||(c[1]!="healthy"&&c[1]!="background"))throw runtime_error("invalid traffic CSV value or ECMP mapping");
   double initial=per_qp_initial?stod(c[9]):0;
   if(per_qp_initial&&(!isfinite(initial)||initial<dcqcn_mlx_config.min_gbps||initial>rate||initial>400))throw runtime_error("invalid per-QP initial rate");
   add_flow(c[0],c[1]=="healthy"?ROLE_HEALTHY:ROLE_BACKGROUND,src,dst,spine,0,timeFromUs(start),rate,bytes,initial);
  }
  if(flows.empty())throw runtime_error("empty traffic CSV");
  LIGHT_TRACE("traffic_input","\"path\":\""+traffic_csv+"\",\"flows\":"+to_string(flows.size())+",\"route_validation\":\"existing_ecmp_hash\"");
 }
void emit_resolved_config(){LIGHT_TRACE("config","\"config_extension\":\"receiver_metadata\",\"scope\":\""+string(rx_metadata_budget.per_nic()?"per_nic":"experiment_global")+"\",\"scope_capacity_entries\":"+to_string(rx_metadata_budget.capacity())+",\"total_capacity_entries\":"+to_string(rx_metadata_budget.total_capacity(nic_count)));LIGHT_TRACE("config","\"config_extension\":\"pfc_headroom\",\"per_port_bytes\":"+to_string(study_headroom_bytes));LIGHT_TRACE("pretrim_fc_config","\"enabled\":"+string(pretrim_fc_enabled?"true":"false")+",\"scope\":\"source_nic_destination_nic\",\"fallback_rtt_us\":"+to_string(timeAsUs(pretrim::NETWORK_RTT_PS))+",\"initial_recovery_bdp_packets\":"+to_string(pretrim::network_bdp_wire_packets(WIRE))+",\"max_backoff_rtts\":16,\"probe_timeout_us\":1000");if(artifact_lb_enabled)LIGHT_TRACE("artifact_alignment_config","\"upstream_commit\":\"b751588745b57e8264ce22d9a40df67bdedd62c0\",\"lb_implementation\":\"artifact\",\"a2a_cc\":\""+artifact_cc_name+"\",\"entropy_values\":65535,\"reps_buffer_entries\":8,\"reps_freeze_ps\":"+to_string(artifact_reps_freeze_ps)+",\"initial_cwnd_packets\":50,\"cc_logical_mtu_bytes\":"+to_string(PAYLOAD)+",\"pretrim_exemption\":true,\"nscc_initial_network_rtt_ps\":"+to_string(pretrim::NETWORK_RTT_PS)+"");LIGHT_TRACE("ops_config","\"selection\":\"per_packet_random_16bit_entropy_freebsd_hash\",\"rng\":\"per_qp_splitmix64_independent\",\"retransmission_draws_fresh_entropy\":true");if(!artifact_lb_enabled)LIGHT_TRACE("common_cc_config","\"name\":\"mprdma_cc\",\"scope\":\"Hybrid_A2A_only\",\"initial_cwnd_bytes\":"+to_string(50*PAYLOAD)+",\"logical_mtu_bytes\":"+to_string(PAYLOAD)+",\"nack_semantics\":\"Common-NACK-Semantics\",\"pretrim_direct_decrease\":false,\"upstream_commit\":\"b751588745b57e8264ce22d9a40df67bdedd62c0\"");if(unordered_enabled)LIGHT_TRACE("config","\"config_extension\":\"transport_profile\",\"profile\":\"unordered\",\"range_psn\":16384,\"sack_bits\":64,\"shared_ooo_entries\":4096,\"nic_send_descriptors\":16384,\"rto_us\":"+to_string(transport_rto_us())+",\"cc_ecmp\":\"existing_dcqcn\",\"cc_mp\":\"native_mp\",\"cc_reps\":\"author_uec_mprdma_cc\",\"reps_initial_cwnd_packets\":50,\"reps_max_cwnd_packets\":16384");if(!artifact_lb_enabled)LIGHT_TRACE("config","\"config_extension\":\"protocol_wiring\",\"version\":\"v7g-protocol-wiring-v1\",\"end_us\":"+to_string(wiring_end_us)+",\"mp_native_window_connected\":true,\"reps_freezing_connected\":true,\"reps_freeze_interval_us\":100");LIGHT_TRACE("config","\"config_extension\":\"study_hysteresis\",\"study_version\":\"v7g-victim-ooo-h32-v1\",\"pfc_hysteresis_bytes\":"+to_string(study_hysteresis_bytes)+",\"xon_floor_bytes\":8192");LIGHT_TRACE("config","\"config_extension\":\"sender_window\",\"sender_window_psn\":"+to_string(diagnostic_sender_window_psn)+",\"sender_window_bytes\":"+to_string(diagnostic_sender_window_psn*PAYLOAD));LIGHT_TRACE("config","\"config_extension\":\"last_hop_ecn\",\"enabled\":"+string(last_hop_ecn?"true":"false"));LIGHT_TRACE("resolved_config","\"trim_induced_ce\":"+string(trim_induced_ce?"true":"false")+",\"model_version\":\""+string(topology_profile=="leaf8x16"?"queue-fixed-v7g-host-attachment-v1":"queue-fixed-v7r-rejection-feedback-v2")+"\",\"scenario\":\""+scenario+"\",\"group\":\""+group+"\",\"seed\":"+to_string(seed)+",\"protocol\":\""+protocol+"\",\"lb\":\""+lb+"\",\"cc_cli\":\""+cc+"\",\"reliable_transport\":\""+reliable_transport+"\",\"trim_feedback\":\""+trim_feedback+"\",\"trim_mode\":\""+trim_mode+"\",\"pretrim_gate\":\""+pretrim_gate+"\",\"trim_scope\":\""+trim_scope+"\",\"trim_ce\":\""+trim_ce+"\",\"rx_mode\":\""+string(fault?"pause":"normal")+"\",\"rx_window_psn\":"+to_string(rx_window_psn)+",\"rx_shared_metadata_entries\":"+to_string(rx_shared_entries)+",\"nic_rx_capacity_bytes\":"+to_string(nic_rx_capacity_bytes)+",\"nic_control_queue_packets\":"+to_string(control_queue_packets)+",\"nic_control_servers\":"+to_string(control_servers)+",\"nic_control_service_ns\":"+to_string(control_service_ns)+",\"reps_trim_freezing_extension\":"+(reps_trim_freezing_extension?"true":"false")+",\"pause_duration_us\":"+to_string(pause_duration_us)+",\"fault_start_us\":"+to_string(fault_start_us)+",\"healthy_start_us\":"+to_string(healthy_start_us)+",\"trim_threshold_bytes\":"+to_string(trim_threshold_bytes)+",\"leaf_total_bytes\":"+to_string(leaf_total_bytes)+",\"spine_total_bytes\":"+to_string(spine_total_bytes)+",\"background_senders\":"+to_string(background_senders)+",\"background_bytes_per_sender\":"+to_string(background_packets*4096)+",\"background_source_rate_gbps\":"+to_string(background_source_rate>0?background_source_rate:320.0/max<uint32_t>(1,background_senders))+",\"leaf_ecn_kmin_bytes\":"+to_string(leaf_ecn_kmin)+",\"leaf_ecn_kmax_bytes\":"+to_string(leaf_ecn_kmax)+",\"spine_ecn_kmin_bytes\":"+to_string(spine_ecn_kmin)+",\"spine_ecn_kmax_bytes\":"+to_string(spine_ecn_kmax)+",\"ecn_pmax\":"+to_string(ecn_pmax)+",\"ecn_seed\":"+to_string(ecn_seed)+",\"ecn_queue_sample\":\"post_dequeue_data_memory_bytes\",\"cc_model\":\""+string(artifact_lb_enabled?("artifact_"+artifact_cc_name+"_controlled_QPs_background_dcqcn"):unordered_enabled&&hybrid_qp_enabled?"common_mprdma_cc_A2A_background_dcqcn":unordered_enabled?"full_dcqcn_ecmp_native_mp_uec_dctcp_reps":"full_dcqcn_for_glb_roce_native_mprdma_per_ack_reps_adapted")+"\",\"dcqcn_model\":\""+dcqcn_model+"\",\"ecn_scope\":\""+string(source_leaf_ecn?"all":"legacy-downstream")+"\",\"dcqcn_g\":"+to_string((dcqcn_model=="mlx"||dcqcn_model=="nvidia-barre")?dcqcn_mlx_config.g:1.0/256)+",\"dcqcn_recovery_timer_us\":"+to_string((dcqcn_model=="mlx"||dcqcn_model=="nvidia-barre")?dcqcn_mlx_config.recovery_us:legacy_profile().recovery_us)+",\"dcqcn_byte_threshold_bytes\":"+to_string(dcqcn_model=="nvidia-barre"?dcqcn_mlx_config.byte_reset:(dcqcn_model=="mlx"?0:10485760))+",\"dcqcn_fast_recovery_cycles\":"+to_string(dcqcn_mlx_config.fast_cycles)+",\"dcqcn_active_increase_gbps\":"+to_string((dcqcn_model=="mlx"||dcqcn_model=="nvidia-barre")?dcqcn_mlx_config.ai_gbps:legacy_profile().ai)+",\"dcqcn_hyper_increase_gbps\":"+to_string((dcqcn_model=="mlx"||dcqcn_model=="nvidia-barre")?dcqcn_mlx_config.hai_gbps:legacy_profile().hai)+",\"topology_profile\":\""+topology_profile+"\",\"leaf_count\":"+to_string(leaf_count)+",\"spine_count\":"+to_string(spine_count)+",\"nics_per_leaf\":"+to_string(nics_per_leaf)+",\"nic_count\":"+to_string(nic_count)+",\"leaf_physical_ports\":"+to_string(leaf_physical_ports)+",\"spine_physical_ports\":"+to_string(spine_physical_ports)+",\"gate_probe_active_spines\":"+to_string(gate_probe_active_spines)+",\"data_mtu_bytes\":"+to_string(WIRE)+",\"max_payload_bytes\":"+to_string(PAYLOAD)+",\"packet_header_bytes\":"+to_string(HEADER_WIRE)+",\"link_rate_gbps\":400,\"propagation_ns\":"+to_string(pretrim::NETWORK_PROPAGATION_NS)+",\"pipeline_ns\":"+to_string(pretrim::NETWORK_PIPELINE_NS)+",\"initial_network_rtt_ps\":"+to_string(pretrim::NETWORK_RTT_PS)+",\"initial_network_bdp_bytes\":"+to_string(pretrim::NETWORK_BDP_BYTES)+",\"initial_srtt_us\":"+to_string(timeAsUs(pretrim::NETWORK_RTT_PS))+",\"lossless_pg\":3,\"dynamic_xoff_formula\":\"8192+shared_free/8\",\"receiver_feedback_boundary\":\"attempt_qualified_reverse_network_feedback\"");}
 void run(){
  LIGHT_TRACE("trim_execution_config","\"model\":\""+(trim_adaptive_gamma>0?string("legacy-poll-writeback"):trim_execution_model)+"\",\"policy\":\""+(trim_adaptive_gamma>0?string("legacy-shared-gamma"):string(pretrim::trim_policy_name(trim_threshold_policy)))+
   "\",\"enabled\":"+(pretrim?"true":"false")+",\"poll_us\":"+to_string(trim_adaptive_gamma>0?trim_poll_us:trim_pfc_poll_us)+",\"poll_phase_us\":0,\"install_delay_us\":"+to_string(trim_adaptive_gamma>0?trim_writeback_us:0)+",\"pfc_read_delay_us\":"+to_string(trim_execution_model=="polled"?trim_pfc_read_delay_us:0)+",\"rho_ppm\":"+to_string(trim_ingress_rho_ppm)+
   ",\"ingress_margin_bytes\":"+to_string(trim_ingress_margin_bytes)+",\"data_priority\":3");
  if(pretrim&&trim_execution_model=="polled")schedule(ev.now(),[this](){poll_trim_execution();});
  if(trim_adaptive_gamma>0){trace0("adaptive_threshold_config","\"gamma\":"+to_string(trim_adaptive_gamma)+",\"poll_us\":"+to_string(trim_poll_us)+",\"writeback_us\":"+to_string(trim_writeback_us)+",\"accounting\":\"MMU_shared_free_plus_egress_total_data_bytes\"");schedule(ev.now(),[this](){poll_trim_threshold();});}
  LIGHT_TRACE("config","\"packet_sim\":true,\"seed\":"+to_string(seed)+",\"group\":\""+group+"\",\"scenario\":\""+scenario+"\",\"cc\":\""+cc+"\",\"trim_ce\":\""+trim_ce+"\",\"trim_mode\":\""+trim_mode+"\",\"pretrim_gate\":\""+pretrim_gate+"\",\"trim_scope\":\""+trim_scope+"\",\"rx_mode\":\""+string(fault?"pause":"normal")+"\",\"dcqcn_g\":"+to_string((dcqcn_model=="mlx"||dcqcn_model=="nvidia-barre")?dcqcn_mlx_config.g:1.0/256)+",\"dcqcn_kmin\":"+to_string(leaf_ecn_kmin)+",\"dcqcn_kmax\":"+to_string(leaf_ecn_kmax));
  emit_resolved_config();if(!artifact_lb_enabled)LIGHT_TRACE("mprdma_config","\"probe_probability\":"+to_string(mprdma_probe_probability)+",\"probe_period\":\"measured_srtt\",\"ooo_delta_psn\":32,\"initial_cwnd_packets\":128,\"burst_timer_fraction_rtt\":0.5,\"max_packets_per_ack\":2");emit_inventory();
  if(!traffic_csv.empty()){
   load_traffic_csv();
    }else if(scenario=="pacing_single"||scenario=="pacing_shared"){
   // Real CE/CNP diagnostic: one or four QPs on NIC0 share the normal
   // network with three persistent, independently sourced competing QPs.
   int qps=scenario=="pacing_single"?1:4;
   for(int i=0;i<qps;i++)add_flow("pacer-0-qp"+to_string(i),ROLE_HEALTHY,0,112,i,4096,us(20),100.0);
   for(int i=0;i<3;i++)add_flow("competitor-"+to_string(16*(i+1)),ROLE_BACKGROUND,16*(i+1),112,i+4,4096,us(20),200.0);
  }else if(scenario=="v5_a2a_probe"){
   // Preserve the V5 traffic shape on leaf8x16 without reusing the paused RNIC.
   // Two healthy participants per Leaf form 240 ordered 256-KiB transfers.
   const int healthy[]={0,1,16,17,32,33,48,49,64,65,80,81,96,97,114,115};
   const int background[]={4,5,20,21,36,37,52,53,68,69,84,85};
   for(int a=0;a<16;a++)for(int b=0;b<16;b++)if(a!=b)
    add_flow("healthy-"+to_string(healthy[a])+"-"+to_string(healthy[b]),ROLE_HEALTHY,healthy[a],healthy[b],ecmp(healthy[a],healthy[b]),64,us(healthy_start_us));
   for(uint32_t i=0;i<background_senders;i++)
    add_flow("background-"+to_string(background[i])+"-to-112",ROLE_BACKGROUND,background[i],112,ecmp(background[i],112),background_packets,us(20),background_source_rate>0?background_source_rate:320.0/background_senders);
  }else if(scenario=="jct_a2a"||scenario=="jct_permutation"){
   jct_mode=true;flows.reserve(6000);
  }else if(scenario=="minimal"||scenario=="pfc_victim"){
   int bs[]={4,5,6,7,12,13,14,15,20,21,22,23},counts[8]={0};
   for(int i=0;i<12;i++)counts[ecmp(bs[i],28)]++;
   int vp=max_element(counts,counts+8)-counts,rp=0;while(rp<8&&counts[rp])rp++;if(rp==8)rp=(vp+1)%8;
   uint32_t start=scenario=="pfc_victim"?180:100;uint64_t packets=scenario=="pfc_victim"?256:64;add_flow("victim",ROLE_DIAGNOSTIC,0,29,vp,packets,us(start));add_flow("reference",ROLE_DIAGNOSTIC,1,17,rp,packets,us(start));
  }else if(scenario=="link_fault"||scenario=="link_fault_notify"){
   add_flow("link-fault-flow",ROLE_DIAGNOSTIC,0,24,0,512,us(20),200.0);
  }else if(scenario=="asymmetric_paths"||scenario=="path_probe_recovery"){
   add_flow("asymmetric",ROLE_DIAGNOSTIC,0,24,0,scenario=="path_probe_recovery"?4096:512,us(20),200.0);
  }else if(scenario=="cc_probe"){
   for(int i=0;i<4;i++)add_flow("probe-"+to_string(i),ROLE_DIAGNOSTIC,4+i,28,i,4096,us(20),200.0);
  }else if(scenario=="path_compete_shared"||scenario=="path_compete_split"){
   add_flow("competition-a",ROLE_DIAGNOSTIC,0,24,0,1024,us(20),400.0);
   add_flow("competition-b",ROLE_DIAGNOSTIC,8,25,scenario=="path_compete_shared"?0:1,1024,us(20),400.0);
  }else if(scenario=="multi_pause"){
   int healthy[]={0,1,2,3,8,9,10,11,16,17,18,19,24,25,26,27};
   for(int a=0;a<16;a++){int b=(a+5)%16;add_flow("healthy-"+to_string(healthy[a])+"-"+to_string(healthy[b]),ROLE_HEALTHY,healthy[a],healthy[b],ecmp(healthy[a],healthy[b]),64,us(100));}
   int sources[]={4,5,6,7,12,13,14,15,20,21,22,23};
   for(uint32_t i=0;i<background_senders;i++){int dst=pause_nics[i%pause_nics.size()];add_flow("background-"+to_string(sources[i])+"-to-"+to_string(dst),ROLE_BACKGROUND,sources[i],dst,ecmp(sources[i],dst),background_packets,us(20),background_source_rate>0?background_source_rate:320.0/background_senders);}
  }else if(scenario=="permutation"){
   int h[]={0,1,2,3,8,9,10,11,16,17,18,19,24,25,26,27};
   for(int a=0;a<16;a++){int b=(a+5)%16;add_flow("healthy-"+to_string(h[a])+"-"+to_string(h[b]),ROLE_HEALTHY,h[a],h[b],ecmp(h[a],h[b]),64,us(100));}
  }else{
   int h[]={0,1,2,3,8,9,10,11,16,17,18,19,24,25,26,27};
   for(int a=0;a<16;a++)for(int b=0;b<16;b++)if(a!=b)add_flow("healthy-"+to_string(h[a])+"-"+to_string(h[b]),ROLE_HEALTHY,h[a],h[b],ecmp(h[a],h[b]),64,us(100));
  }
  if(traffic_csv.empty()&&scenario!="pacing_single"&&scenario!="pacing_shared"&&scenario!="v5_a2a_probe"&&scenario!="cc_probe"&&scenario!="multi_pause"&&scenario!="link_fault"&&scenario!="link_fault_notify"&&scenario.find("path_compete_")!=0){int s[]={4,5,6,7,12,13,14,15,20,21,22,23};for(uint32_t i=0;i<background_senders;i++)add_flow("background-"+to_string(s[i]),ROLE_BACKGROUND,s[i],28,ecmp(s[i],28),background_packets,us(20),background_source_rate>0?background_source_rate:320.0/background_senders);}
  for(size_t i=0;i<flows.size();i++){FlowState*f=&flows[i];trace(f->start,"path","\"flow\":\""+f->name+"\",\"flow_role\":\""+flow_role_name(f->role)+"\",\"src\":"+to_string(f->src)+",\"dst\":"+to_string(f->dst)+",\"spine\":"+to_string(f->spine));schedule(f->start,[this,f](){send_next(f,0);});}
  if(jct_mode)schedule(us(100),[this](){start_jct_round();});
  if(scenario=="link_fault"||scenario=="link_fault_notify"){
   schedule(us(link_down_us),[this](){link_down[fault_port]=true;++link_failure_generation[fault_port];LIGHT_TRACE("link_down","\"port\":\""+fault_port+"\",\"serializer_busy\":"+(ports[fault_port].busy?"true":"false")+",\"queued_data\":"+to_string(ports[fault_port].data.size())+",\"queued_control\":"+to_string(ports[fault_port].control.size()+ports[fault_port].mac_control.size()));if(scenario=="link_fault_notify")schedule(ev.now()+us(link_notify_delay_us),[this](){LIGHT_TRACE("link_state_notification_send","\"port\":\""+fault_port+"\",\"state\":\"down\"");transmit("spine0-leaf0-control",64,[this](){notified_bad_spines.insert(0);previously_notified_spines.insert(0);LIGHT_TRACE("link_state_notification_arrive","\"port\":\""+fault_port+"\",\"state\":\"down\",\"scope\":\"source_leaf0\"");});});});
   schedule(us(link_up_us),[this](){link_down[fault_port]=false;LIGHT_TRACE("link_up","\"port\":\""+fault_port+"\",\"queued_data\":"+to_string(ports[fault_port].data.size())+",\"queued_control\":"+to_string(ports[fault_port].control.size()+ports[fault_port].mac_control.size()));LIGHT_TRACE("link_service_resume","\"port\":\""+fault_port+"\"");try_service(fault_port);if(scenario=="link_fault_notify")schedule(ev.now()+us(link_notify_delay_us),[this](){LIGHT_TRACE("link_state_notification_send","\"port\":\""+fault_port+"\",\"state\":\"up\"");transmit("spine0-leaf0-control",64,[this](){notified_bad_spines.erase(0);LIGHT_TRACE("link_state_notification_arrive","\"port\":\""+fault_port+"\",\"state\":\"up\",\"scope\":\"source_leaf0\"");});});});
  }
  if(fault){
   for(size_t i=0;i<pause_nics.size();i++){int nic=pause_nics[i];uint32_t offset=pause_offsets_us.size()==1?pause_offsets_us[0]:pause_offsets_us[i];
    schedule(us(fault_start_us+offset),[this,nic](){endpoints[nic].consume_gbps=fault_consume_gbps;endpoints[nic].consuming=fault_consume_gbps>0;LIGHT_TRACE("nic_consume_pause","\"nic\":"+to_string(nic));LIGHT_TRACE("host_consume_rate","\"nic\":"+to_string(nic)+",\"rate_gbps\":"+to_string(fault_consume_gbps));start_endpoint_consume(nic);});
    schedule(us(fault_start_us+offset+pause_duration_us),[this,nic](){endpoints[nic].consume_gbps=400;endpoints[nic].consuming=true;LIGHT_TRACE("nic_consume_resume","\"nic\":"+to_string(nic));LIGHT_TRACE("host_consume_rate","\"nic\":"+to_string(nic)+",\"rate_gbps\":400");start_endpoint_consume(nic);});
   }
  }
  EventList::setEndtime(us(jct_mode?100000:wiring_end_us));while(ev.doNextEvent()){light_dispatched_events++;}emit_dcqcn_lb_summary();emit_unordered_summary();emit_fc_summary();emit_receiver_audit();summary();emit_pause_summary();emit_retransmit_breakdown();emit_role_summary();emit_jct_summary();emit_probe_summary();emit_light_summary();
 }
};}
int main(int argc,char**argv){
 double fault_consume_rate_arg=0;bool omit_mmu_samples_arg=false;
 string g="P0",s="minimal",cc="fixed",trim_ce="off",rx_mode="auto",lb="ecmp",protocol="dcqcn",reliable_transport="legacy_selective_rto",trim_feedback="missing_ce_path_v1",reps_trim_freezing="on",pause_nics_arg="28",pause_offsets_arg="0",link_fault_port="spine0-leaf3",topology_profile="legacy32";
 string traffic_csv_arg;string rx_metadata_scope_arg="nic";string trim_induced_ce_arg="off";bool trim_enabled=true,compact=false,metrics_only=false;int seed=13;uint32_t pause_us=200,fault_start_us=50,healthy_start_us=100,background_senders=12,link_down_us=30,link_up_us=80,link_notify_delay_us=0,nic_control_queue_packets=4096,nic_control_servers=1,gate_probe_active_spines=8;uint64_t background_kib=1024,threshold_kib=100,leaf_mib=8,spine_mib=2,leaf_ecn_kmin_kib=8,leaf_ecn_kmax_kib=16,spine_ecn_kmin_kib=8,spine_ecn_kmax_kib=16,ecn_seed=0,rx_window_psn=64,rx_shared_entries=4096,nic_rx_capacity_kib=512;double background_source_rate=0,ecn_pmax=1.0,mprdma_probe_probability=0.01,nic_control_service_ns=7.8125;
 for(int j=1;j+1<argc;++j)if(string(argv[j])=="--dcqcn-model")dcqcn_model=argv[j+1];
 if(dcqcn_model=="dcqcn"){
  dcqcn_model="nvidia-barre";dcqcn_mlx_config=pretrim::DcqcnMlxConfig::selected_default();
  dcqcn_pacing="qp";dcqcn_feedback="cnp";
  leaf_ecn_kmin_kib=spine_ecn_kmin_kib=250;leaf_ecn_kmax_kib=spine_ecn_kmax_kib=1500;
 }else if(dcqcn_model=="nvidia-barre"){dcqcn_mlx_config=pretrim::DcqcnMlxConfig::nvidia_barre();dcqcn_pacing="qp";dcqcn_feedback="cnp";}
 // Window-CC defaults precede parsing so explicit waterlines still override them.
 string window_default_cc;
 for(int j=1;j+1<argc;++j)if(string(argv[j])=="--window-cc")window_default_cc=argv[j+1];
 for(int i=1;i<argc;i++){
  string a=argv[i];
  if(a=="--group"&&i+1<argc)g=argv[++i];else if(a=="--seed"&&i+1<argc)seed=atoi(argv[++i]);
  else if(a=="--pfc-headroom-kib"&&i+1<argc){uint64_t v=stoull(argv[++i]);if(v==0||v>1048576)return 2;study_headroom_bytes=v*1024;}
  else if(a=="--pfc-hysteresis-bytes"&&i+1<argc){study_hysteresis_bytes=stoull(argv[++i]);if(study_hysteresis_bytes!=16384&&study_hysteresis_bytes!=32768)return 2;}
  else if(a=="--study-end-us"&&i+1<argc){wiring_end_us=stoull(argv[++i]);if(wiring_end_us<5000||wiring_end_us>250000)return 2;}
  else if(a=="--fault-consume-gbps"&&i+1<argc)fault_consume_rate_arg=stod(argv[++i]);
  else if(a=="--omit-mmu-samples")omit_mmu_samples_arg=true;
  else if(a=="--lb-implementation"&&i+1<argc){string v=argv[++i];if(v!="legacy"&&v!="artifact")return 2;artifact_lb_enabled=v=="artifact";}
  else if(a=="--window-cc"&&i+1<argc){artifact_cc_name=argv[++i];if(artifact_cc_name!="mprdma_cc"&&artifact_cc_name!="nscc")return 2;independent_window_cc=true;}
  else if(a=="--hybrid-common-cc"&&i+1<argc){if(string(argv[++i])!="mprdma_cc")return 2;hybrid_common_window_cc=true;}
  else if(a=="--window-initial-cwnd"&&i+1<argc){string value=argv[++i];if(value!="bdp"&&value!="reps")return 2;reps_window_iw_bdp=value=="bdp";}
  else if(a=="--window-cc-profile"&&i+1<argc){string value=argv[++i];if(value!="legacy"&&value!="reps-mprdma")return 2;reps_mprdma_window_profile=value=="reps-mprdma";}
  else if(a=="--cc-trace-port"&&i+1<argc){cc_trace_port=argv[++i];}
  else if(a=="--ecn-bdp-profile"&&i+1<argc){if(string(argv[++i])!="uet")return 2;uet_ecn_profile=true;}
  else if(a=="--a2a-cc"&&i+1<argc){artifact_cc_name=argv[++i];if(artifact_cc_name!="mprdma_cc"&&artifact_cc_name!="nscc")return 2;}
  else if(a=="--reps-freeze-us"&&i+1<argc){double v=stod(argv[++i]);if(!isfinite(v)||v<0)return 2;artifact_reps_freeze_ps=(uint64_t)(v*1000000.);}
  else if(a=="--topology-profile"&&i+1<argc)topology_profile=argv[++i];
  else if(a=="--traffic-csv"&&i+1<argc)traffic_csv_arg=argv[++i];else if(a=="--scenario"&&i+1<argc)s=argv[++i];else if(a=="--cc"&&i+1<argc)cc=argv[++i];
  else if(a=="--trim-induced-ce"&&i+1<argc)trim_induced_ce_arg=argv[++i];
  else if(a=="--trim-ce"&&i+1<argc)trim_ce=argv[++i];
  else if(a=="--rx-mode"&&i+1<argc)rx_mode=argv[++i];else if(a=="--lb"&&i+1<argc)lb=argv[++i];
  else if(a=="--dcqcn-model"&&i+1<argc)++i; // Already resolved before overrides.
  else if(a=="--last-hop-ecn"&&i+1<argc){string v=argv[++i];if(v!="on"&&v!="off")return 2;last_hop_ecn=v=="on";}
  else if(a=="--ecn-scope"&&i+1<argc){string v=argv[++i];if(v!="all"&&v!="legacy-downstream")return 2;source_leaf_ecn=v=="all";}
  else if(a=="--dcqcn-pacing"&&i+1<argc)dcqcn_pacing=argv[++i];
  else if(a=="--dcqcn-feedback"&&i+1<argc)dcqcn_feedback=argv[++i];
  else if(a=="--dcqcn-alpha-initial"&&i+1<argc){double v=stod(argv[++i]);if(!isfinite(v)||v<0||v>1)return 2;dcqcn_mlx_config.alpha_initial_override=v;}
  else if(a=="--dcqcn-first-cnp-initialize"&&i+1<argc){string v=argv[++i];if(v!="on"&&v!="off")return 2;dcqcn_mlx_config.first_cnp_initialize=v=="on";}
  else if(a=="--dcqcn-fast-cycles"&&i+1<argc)dcqcn_mlx_config.fast_cycles=stoul(argv[++i]);
  else if(a=="--dcqcn-min-dec-percent"&&i+1<argc){
   string v=argv[++i];if(v.empty()||v.size()>3||v.find_first_not_of("0123456789")!=string::npos){cerr<<"invalid DCQCN min-dec-percent\n";return 2;}
   unsigned percent=stoul(v);if(percent>100){cerr<<"DCQCN min-dec-percent must be 0..100\n";return 2;}
   dcqcn_mlx_config.min_dec_percent=percent;dcqcn_min_dec_override=true;
  }
  else if(a=="--dcqcn-g"&&i+1<argc)dcqcn_mlx_config.g=stod(argv[++i]);
  else if(a=="--dcqcn-alpha-us"&&i+1<argc)dcqcn_mlx_config.alpha_us=stod(argv[++i]);
  else if(a=="--dcqcn-decrease-us"&&i+1<argc)dcqcn_mlx_config.decrease_us=stod(argv[++i]);
  else if(a=="--dcqcn-recovery-us"&&i+1<argc)dcqcn_mlx_config.recovery_us=stod(argv[++i]);
  else if(a=="--dcqcn-cnp-us"&&i+1<argc)dcqcn_mlx_config.cnp_us=stod(argv[++i]);
  else if(a=="--dcqcn-initial-rate-gbps"&&i+1<argc){dcqcn_mlx_config.initial_gbps=stod(argv[++i]);if(!isfinite(dcqcn_mlx_config.initial_gbps)||dcqcn_mlx_config.initial_gbps<=0||dcqcn_mlx_config.initial_gbps>400)return 2;}
  else if(a=="--dcqcn-ai-gbps"&&i+1<argc)dcqcn_mlx_config.ai_gbps=stod(argv[++i]);
  else if(a=="--dcqcn-hai-gbps"&&i+1<argc)dcqcn_mlx_config.hai_gbps=stod(argv[++i]);
  else if(a=="--dcqcn-min-gbps"&&i+1<argc)dcqcn_mlx_config.min_gbps=stod(argv[++i]);
  else if(a=="--dcqcn-first-cnp-rate"&&i+1<argc)dcqcn_mlx_config.first_cnp_rate=stod(argv[++i]);
  else if(a=="--dcqcn-clamp-target"&&i+1<argc){string v=argv[++i];if(v!="on"&&v!="off")return 2;dcqcn_mlx_config.clamp_target=v=="on";}
  else if(a=="--trace-level"&&i+1<argc){string value=argv[++i];if(value!="full"&&value!="summary")return 2;light_summary=value=="summary";}
  else if(a=="--hybrid-qp"&&i+1<argc){string value=argv[++i];if(value!="on"&&value!="off")return 2;hybrid_qp_enabled=value=="on";}
  else if(a=="--hybrid-observation"&&i+1<argc){string value=argv[++i];if(value!="on"&&value!="off")return 2;hybrid_observation_enabled=value=="on";}
  else if(a=="--protocol"&&i+1<argc)protocol=argv[++i];
  else if(a=="--reliable-transport"&&i+1<argc)reliable_transport=argv[++i];
  else if(a=="--trim-feedback"&&i+1<argc)trim_feedback=argv[++i];
  else if(a=="--coupling-observer"&&i+1<argc){string mode=argv[++i];if(mode=="metrics")coupling_observer_mode=3;else if(mode=="rich")coupling_observer_mode=1;else if(mode=="brief")coupling_observer_mode=2;else{cerr<<"invalid observer mode\\n";return 2;}}
  else if(a=="--pause-us"&&i+1<argc)pause_us=stoul(argv[++i]);
  else if(a=="--gate-probe-active-spines"&&i+1<argc)gate_probe_active_spines=stoul(argv[++i]);
  else if(a=="--fault-start-us"&&i+1<argc)fault_start_us=stoul(argv[++i]);
  else if(a=="--healthy-start-us"&&i+1<argc)healthy_start_us=stoul(argv[++i]);
  else if(a=="--pause-nics"&&i+1<argc)pause_nics_arg=argv[++i];
  else if(a=="--pause-offset-us"&&i+1<argc)pause_offsets_arg=argv[++i];
  else if(a=="--link-fault-port"&&i+1<argc)link_fault_port=argv[++i];
  else if(a=="--link-down-us"&&i+1<argc)link_down_us=stoul(argv[++i]);
  else if(a=="--link-up-us"&&i+1<argc)link_up_us=stoul(argv[++i]);
  else if(a=="--link-notify-delay-us"&&i+1<argc)link_notify_delay_us=stoul(argv[++i]);
  else if(a=="--pretrim-flow-control"&&i+1<argc){string v=argv[++i];if(v!="on"&&v!="off")return 2;pretrim_fc_enabled=v=="on";}
  else if(a=="--fc-recovery-diagnostics"&&i+1<argc){string v=argv[++i];if(v!="on"&&v!="off")return 2;fc_recovery_diagnostics=v=="on";}
  else if(a=="--pretrim-fc-fast-resume"&&i+1<argc){string v=argv[++i];if(v!="on"&&v!="off")return 2;pretrim_fc_fast_resume=v=="on";}
  else if(a=="--pretrim-fc-extra-probe"&&i+1<argc){string v=argv[++i];if(v!="on"&&v!="off")return 2;pretrim_fc_extra_probe=v=="on";}
  else if(a=="--pretrim-fc-event-resume"&&i+1<argc){string v=argv[++i];if(v!="off"&&v!="E0"&&v!="E1"&&v!="Batched")return 2;pretrim_event_resume=v=="E0"?1:v=="E1"?2:v=="Batched"?3:0;}
  else if(a=="--event-victim-diagnostics"&&i+1<argc){string v=argv[++i];if(v!="on"&&v!="off")return 2;event_victim_diagnostics=v=="on";}
  else if(a=="--blocked-long-diagnostics"&&i+1<argc){string v=argv[++i];if(v!="on"&&v!="off")return 2;blocked_long_diagnostics=v=="on";}
  else if(a=="--switch-mode"&&i+1<argc){string value=argv[++i];if(value!="lossy"&&value!="lossless")return 2;lossy_switch=value=="lossy";}
  else if(a=="--trim-execution-model"&&i+1<argc){trim_execution_model=argv[++i];trim_execution_explicit=true;if(trim_execution_model!="ideal"&&trim_execution_model!="polled")return 2;}
  else if(a=="--trim-pfc-poll-us"&&i+1<argc){trim_pfc_poll_us=stod(argv[++i]);trim_pfc_poll_explicit=true;if(!isfinite(trim_pfc_poll_us)||trim_pfc_poll_us<0.000001||trim_pfc_poll_us>1000000)return 2;}
  else if(a=="--trim-pfc-read-delay-us"&&i+1<argc){trim_pfc_read_delay_us=stod(argv[++i]);trim_pfc_delay_explicit=true;if(!isfinite(trim_pfc_read_delay_us)||trim_pfc_read_delay_us<0||trim_pfc_read_delay_us>1000000)return 2;}
  else if(a=="--trim-tx-margin-kib"&&i+1<argc){string v=argv[++i];size_t end=0;uint64_t k=stoull(v,&end);if(trim_new_policy_explicit||end!=v.size()||v[0]=='-'||k>UINT64_MAX/KiB)return 2;trim_ingress_margin_bytes=k*KiB;trim_threshold_policy=pretrim::TrimThresholdPolicy::TxMargin;trim_new_policy_explicit=true;}
  else if(a=="--trim-ingress-rho"&&i+1<argc){double r=stod(argv[++i]);if(trim_new_policy_explicit||!isfinite(r)||r<0.000001||r>=1)return 2;trim_ingress_rho_ppm=static_cast<uint32_t>(llround(r*1000000));if(trim_ingress_rho_ppm>=1000000)return 2;trim_threshold_policy=pretrim::TrimThresholdPolicy::Rho;trim_new_policy_explicit=true;}
  else if(a=="--trim-ingress-margin-kib"&&i+1<argc){string v=argv[++i];size_t end=0;uint64_t k=stoull(v,&end);if(trim_new_policy_explicit||end!=v.size()||v[0]=='-'||k>UINT64_MAX/KiB)return 2;trim_ingress_margin_bytes=k*KiB;trim_threshold_policy=pretrim::TrimThresholdPolicy::Ingress;trim_new_policy_explicit=true;}
  else if(a=="--trim-adaptive-gamma"&&i+1<argc){trim_adaptive_gamma=stod(argv[++i]);if(!isfinite(trim_adaptive_gamma)||trim_adaptive_gamma<=0)return 2;}
  else if(a=="--trim-poll-us"&&i+1<argc){trim_poll_us=stod(argv[++i]);trim_legacy_timing_explicit=true;if(!isfinite(trim_poll_us)||trim_poll_us<=0)return 2;}
  else if(a=="--trim-writeback-us"&&i+1<argc){trim_writeback_us=stod(argv[++i]);trim_legacy_timing_explicit=true;if(!isfinite(trim_writeback_us)||trim_writeback_us<0)return 2;}
  else if(a=="--trim-threshold"&&i+1<argc){string value=argv[++i];trim_enabled=value!="off";if(trim_enabled){size_t end=0;threshold_kib=stoull(value,&end);if(end!=value.size()||!value.empty()&&value[0]=='-'||threshold_kib>UINT64_MAX/KiB)return 2;}}
  else if(a=="--leaf-buffer-mib"&&i+1<argc)leaf_mib=stoull(argv[++i]);
  else if(a=="--spine-buffer-mib"&&i+1<argc)spine_mib=stoull(argv[++i]);
  else if(a=="--background-senders"&&i+1<argc)background_senders=stoul(argv[++i]);
  else if(a=="--background-kib"&&i+1<argc)background_kib=stoull(argv[++i]);
  else if(a=="--background-source-rate-gbps"&&i+1<argc)background_source_rate=stod(argv[++i]);
  else if(a=="--leaf-ecn-kmin-kib"&&i+1<argc)leaf_ecn_kmin_kib=stoull(argv[++i]);
  else if(a=="--leaf-ecn-kmax-kib"&&i+1<argc)leaf_ecn_kmax_kib=stoull(argv[++i]);
  else if(a=="--spine-ecn-kmin-kib"&&i+1<argc)spine_ecn_kmin_kib=stoull(argv[++i]);
  else if(a=="--spine-ecn-kmax-kib"&&i+1<argc)spine_ecn_kmax_kib=stoull(argv[++i]);
  else if(a=="--ecn-pmax"&&i+1<argc)ecn_pmax=stod(argv[++i]);
  else if(a=="--ecn-seed"&&i+1<argc)ecn_seed=stoull(argv[++i]);
  else if(a=="--transport-profile"&&i+1<argc){string t=argv[++i];if(t!="limited-ooo"&&t!="unordered")return 2;unordered_enabled=t=="unordered";}
  else if(a=="--unordered-test-fault"&&i+1<argc){unordered_test_fault=argv[++i];if(unordered_test_fault!="none"&&unordered_test_fault!="late-first"&&unordered_test_fault!="payload-loss"&&unordered_test_fault!="ack-blackout")return 2;}
  else if(a=="--sender-window-psn"&&i+1<argc){diagnostic_sender_window_psn=stoull(argv[++i]);if(!pretrim::sender_cap_valid(diagnostic_sender_window_psn))return 2;}
  else if(a=="--rx-window-psn"&&i+1<argc)rx_window_psn=stoull(argv[++i]);
  else if(a=="--rx-metadata-scope"&&i+1<argc)rx_metadata_scope_arg=argv[++i];
  else if(a=="--rx-shared-entries"&&i+1<argc)rx_shared_entries=stoull(argv[++i]);
  else if(a=="--nic-rx-capacity-kib"&&i+1<argc)nic_rx_capacity_kib=stoull(argv[++i]);
  else if(a=="--nic-control-queue-packets"&&i+1<argc)nic_control_queue_packets=stoul(argv[++i]);
  else if(a=="--nic-control-servers"&&i+1<argc)nic_control_servers=stoul(argv[++i]);
  else if(a=="--nic-control-service-ns"&&i+1<argc)nic_control_service_ns=stod(argv[++i]);
  else if(a=="--mprdma-probe-probability"&&i+1<argc)mprdma_probe_probability=stod(argv[++i]);
  else if(a=="--reps-trim-freezing"&&i+1<argc)reps_trim_freezing=argv[++i];
  else if(a=="--compact")compact=true;else if(a=="--metrics-only")metrics_only=true;
  else{cerr<<"unknown or incomplete option: "<<a<<"\n";return 2;}
 }
 if(dcqcn_mlx_config.alpha_initial_override>=0&&dcqcn_model!="nvidia-barre")return 2;
 if(dcqcn_min_dec_override&&dcqcn_model!="nvidia-barre"){cerr<<"min-dec-percent requires nvidia-barre\n";return 2;}
 if(pretrim::is_legacy_dcqcn_profile(dcqcn_model)&&(dcqcn_mlx_config.g!=1.0/256||dcqcn_mlx_config.ai_gbps!=5||dcqcn_mlx_config.hai_gbps!=50||dcqcn_mlx_config.min_gbps!=1||dcqcn_mlx_config.first_cnp_rate!=1||dcqcn_mlx_config.alpha_us!=55||dcqcn_mlx_config.decrease_us!=50||dcqcn_mlx_config.recovery_us!=55||dcqcn_mlx_config.cnp_us!=50||dcqcn_mlx_config.clamp_target||dcqcn_mlx_config.fast_cycles!=5||dcqcn_feedback!="cnp")){cerr<<"legacy preserves historical parameters; DCQCN parameter overrides require mlx\n";return 2;}
 if(dcqcn_mlx_config.initial_gbps>0&&(dcqcn_model!="nvidia-barre"||dcqcn_mlx_config.initial_gbps<dcqcn_mlx_config.min_gbps))return 2;
 if(dcqcn_model=="nvidia-barre"&&(dcqcn_feedback!="cnp"||dcqcn_pacing!="qp"||dcqcn_mlx_config.first_cnp_rate!=1)){cerr<<"nvidia-barre requires explicit CNP, live QP pacing and no fixed first-CNP rate override\n";return 2;}
 if(dcqcn_pacing!="reservation"&&dcqcn_pacing!="qp")return 2;
 if((dcqcn_feedback!="cnp"&&dcqcn_feedback!="ack-ce")||!dcqcn_mlx_config.fast_cycles||dcqcn_mlx_config.fast_cycles>1000)return 2;
 if(dcqcn_model!="mlx"&&dcqcn_model!="nvidia-barre"&&!pretrim::is_legacy_dcqcn_profile(dcqcn_model)){cerr<<"invalid dcqcn-model\n";return 2;}
 for(double v:{dcqcn_mlx_config.g,dcqcn_mlx_config.alpha_us,dcqcn_mlx_config.decrease_us,dcqcn_mlx_config.recovery_us,dcqcn_mlx_config.cnp_us,dcqcn_mlx_config.ai_gbps,dcqcn_mlx_config.hai_gbps,dcqcn_mlx_config.min_gbps,dcqcn_mlx_config.first_cnp_rate})if(!isfinite(v)||v<=0){cerr<<"invalid DCQCN parameter\n";return 2;}
 if(dcqcn_mlx_config.g>1||dcqcn_mlx_config.first_cnp_rate>1||dcqcn_mlx_config.min_gbps>400){cerr<<"invalid DCQCN parameter range\n";return 2;}
 if((s!="minimal"&&s!="pfc_victim"&&s!="multi_pause"&&s!="link_fault"&&s!="link_fault_notify"&&s!="a2a"&&s!="permutation"&&s!="jct_a2a"&&s!="jct_permutation"&&s!="cc_probe"&&s!="pacing_single"&&s!="pacing_shared"&&s!="asymmetric_paths"&&s!="path_probe_recovery"&&s!="path_compete_shared"&&s!="path_compete_split"&&s!="pfc_chain_probe"&&s!="v5_a2a_probe")||(cc!="fixed"&&cc!="dcqcn")||(trim_ce!="off"&&trim_ce!="preserve")||(protocol!="ops"&&protocol!="dcqcn"&&protocol!="mprdma"&&protocol!="reps"&&protocol!="glb")||(reliable_transport!="legacy_selective_rto"&&reliable_transport!="finite_rx_selective_v1"&&reliable_transport!="mprdma_native_recovery1")||(trim_feedback!="missing_ce_path_v1"&&trim_feedback!="missing_only_v1")||(topology_profile!="legacy32"&&topology_profile!="leaf8x16")){cerr<<"invalid scenario, topology, protocol, CC, reliability, or trimming feedback configuration\n";return 2;}
 uint32_t configured_nics=topology_profile=="leaf8x16"?128:32,configured_leaf_ports=topology_profile=="leaf8x16"?24:16,configured_spine_ports=topology_profile=="leaf8x16"?8:4;
 if(leaf_mib*MiB<=configured_leaf_ports*8*KiB+configured_leaf_ports*study_headroom_bytes+256*KiB||spine_mib*MiB<=configured_spine_ports*8*KiB+configured_spine_ports*study_headroom_bytes+256*KiB){cerr<<"buffer total is smaller than fixed reservations\n";return 2;}
 if(rx_metadata_scope_arg!="nic"&&rx_metadata_scope_arg!="global"){cerr<<"rx-metadata-scope must be nic or global\n";return 2;}
 if((gate_probe_active_spines!=1&&gate_probe_active_spines!=2&&gate_probe_active_spines!=8)||background_senders>12||background_kib%4||rx_window_psn==0||rx_shared_entries!=4096||nic_rx_capacity_kib==0||nic_control_queue_packets==0||nic_control_servers==0||nic_control_service_ns<=0||mprdma_probe_probability<0||mprdma_probe_probability>1||(reps_trim_freezing!="on"&&reps_trim_freezing!="off")){cerr<<"invalid background shape, receiver hardware, control server, MP-RDMA probe, REPS adaptation, or adaptation\n";return 2;}
 if(leaf_ecn_kmin_kib>=leaf_ecn_kmax_kib||spine_ecn_kmin_kib>=spine_ecn_kmax_kib||ecn_pmax<0||ecn_pmax>1){cerr<<"invalid ECN parameters\n";return 2;}
 if(!ecn_seed)ecn_seed=(uint64_t)(uint32_t)seed^0xd1b54a32d192ed03ULL;
 vector<int>pause_nics;size_t pos=0;while(pos<pause_nics_arg.size()){size_t comma=pause_nics_arg.find(',',pos);int nic=stoi(pause_nics_arg.substr(pos,comma-pos));if(nic<0||nic>=(int)configured_nics){cerr<<"invalid pause NIC\n";return 2;}pause_nics.push_back(nic);if(comma==string::npos)break;pos=comma+1;}if(pause_nics.empty()){cerr<<"empty pause NIC set\n";return 2;}
 vector<uint32_t>pause_offsets;pos=0;while(pos<pause_offsets_arg.size()){size_t comma=pause_offsets_arg.find(',',pos);pause_offsets.push_back(stoul(pause_offsets_arg.substr(pos,comma-pos)));if(comma==string::npos)break;pos=comma+1;}if(pause_offsets.size()!=1&&pause_offsets.size()!=pause_nics.size()){cerr<<"pause offsets must have one value or match pause NIC count\n";return 2;}
 if(trim_induced_ce_arg!="on"&&trim_induced_ce_arg!="off"){cerr<<"invalid trim-induced-ce\n";return 2;}
 if(!isfinite(fault_consume_rate_arg)||fault_consume_rate_arg<0||fault_consume_rate_arg>400){cerr<<"fault consumption must be within0..400Gbps\n";return 2;}
 if(hybrid_qp_enabled&&protocol!="ops"&&protocol!="mprdma"&&protocol!="reps"){cerr<<"Hybrid requires ops, native mprdma or reps\n";return 2;}
 if(protocol=="ops"&&!hybrid_qp_enabled){cerr<<"ops protocol requires Hybrid QP dispatch\n";return 2;}
 if(lb=="reps"&&protocol=="dcqcn"&&(cc!="dcqcn"||hybrid_qp_enabled||!unordered_enabled||artifact_lb_enabled)){cerr<<"standalone REPS LB requires dcqcn protocol/CC, unordered, legacy CC dispatch, no hybrid\n";return 2;}
 if(independent_window_cc&&(artifact_lb_enabled||hybrid_qp_enabled||!unordered_enabled||protocol!="dcqcn"||cc!="dcqcn"||dcqcn_pacing!="qp")){cerr<<"window CC requires standalone dcqcn transport dispatch, legacy LB selection, unordered and QP pacing\n";return 2;}
 if(reps_window_iw_bdp&&!reps_mprdma_window_profile){cerr<<"BDP initial window requires REPS window profile\n";return 2;}
 if(hybrid_common_window_cc&&(!hybrid_qp_enabled||!artifact_lb_enabled||!unordered_enabled||independent_window_cc||artifact_cc_name!="mprdma_cc"||dcqcn_pacing!="qp")){cerr<<"Hybrid common CC requires artifact Hybrid unordered DCTCP with QP pacing\n";return 2;}
 if(reps_mprdma_window_profile&&(!(independent_window_cc||hybrid_common_window_cc)||artifact_cc_name!="mprdma_cc")){cerr<<"REPS window profile requires independent or common Hybrid mprdma_cc\n";return 2;}
 if(artifact_lb_enabled&&!unordered_enabled){cerr<<"artifact alignment requires unordered transport\n";return 2;}
 if(pretrim_event_resume&&(!pretrim_fc_enabled||pretrim_fc_fast_resume||pretrim_fc_extra_probe)){cerr<<"EventResume requires original FC, without FastResume/ExtraProbe\n";return 2;}
 if(unordered_enabled){diagnostic_sender_window_psn=0;rx_window_psn=16384;}
 if(light_summary&&coupling_observer_mode){cerr<<"summary trace does not support legacy coupling-observer modes\n";return 2;}
 cout<<"{\"event\":\"switch_mode_config\",\"mode\":\""<<(lossy_switch?"lossy":"lossless")<<"\",\"nic_pfc_preserved\":true,\"headroom_reclaimed\":false}"<<endl;
 EventList ev;Experiment x(ev,g,seed,s,cc,trim_ce);x.set_trim_induced_ce(trim_induced_ce_arg=="on");
 if(trim_adaptive_gamma>0&&(trim_execution_explicit||trim_pfc_poll_explicit||trim_pfc_delay_explicit||trim_new_policy_explicit)){cerr<<"legacy gamma polling cannot be combined with new trim execution/policy options\n";return 2;}
 if(trim_legacy_timing_explicit&&(trim_execution_explicit||trim_pfc_poll_explicit||trim_pfc_delay_explicit||trim_new_policy_explicit)){cerr<<"legacy trim-poll-us/writeback options cannot configure the new execution model\n";return 2;}
 if((trim_pfc_poll_explicit||trim_pfc_delay_explicit)&&trim_execution_model!="polled"){cerr<<"PFC polling/read delay requires polled execution\n";return 2;}
 if((trim_execution_model=="polled"||trim_new_policy_explicit)&&topology_profile!="leaf8x16"){cerr<<"new trim execution/policies require the leaf8x16 MMU topology\n";return 2;}
 if(trim_adaptive_gamma>0&&(!trim_enabled||topology_profile!="leaf8x16"||lossy_switch)){cerr<<"adaptive threshold requires enabled trimming and lossless leaf8x16\n";return 2;}
 x.set_host_consume(fault_consume_rate_arg,omit_mmu_samples_arg);
 if(lossy_switch&&topology_profile!="leaf8x16"){cerr<<"lossy mode requires leaf8x16 topology\n";return 2;}
 x.set_topology(topology_profile);x.configure(trim_enabled,rx_mode);x.set_pause_nics(pause_nics);x.set_pause_offsets(pause_offsets);
 x.set_link_fault(link_fault_port,link_down_us,link_up_us,link_notify_delay_us);x.set_lb(lb);x.set_protocol(protocol);
 x.set_feedback_contract(reliable_transport,trim_feedback);x.set_rx_window(rx_window_psn);
 x.set_receiver_hardware(rx_shared_entries,nic_rx_capacity_kib,nic_control_queue_packets,nic_control_servers,nic_control_service_ns);
 x.set_rx_metadata_scope(rx_metadata_scope_arg=="nic");
 x.set_mprdma_probe_probability(mprdma_probe_probability);x.set_reps_trim_freezing(reps_trim_freezing=="on");x.set_compact(compact);x.set_metrics_only(metrics_only);
 x.set_experiment_params(pause_us,threshold_kib*KiB,leaf_mib*MiB,spine_mib*MiB);
 uint64_t leaf_lo=leaf_ecn_kmin_kib*KiB,leaf_hi=leaf_ecn_kmax_kib*KiB;
 uint64_t spine_lo=spine_ecn_kmin_kib*KiB,spine_hi=spine_ecn_kmax_kib*KiB;
 if(window_default_cc=="mprdma_cc"){
  uint64_t packets=pretrim::network_bdp_wire_packets(WIRE);
  auto specified=[&](const string& flag){for(int j=1;j<argc;++j)if(string(argv[j])==flag)return true;return false;};
  if(!specified("--leaf-ecn-kmin-kib"))leaf_lo=((packets+4)/5)*WIRE;
  if(!specified("--leaf-ecn-kmax-kib"))leaf_hi=((4*packets+4)/5)*WIRE;
  if(!specified("--spine-ecn-kmin-kib"))spine_lo=((packets+4)/5)*WIRE;
  if(!specified("--spine-ecn-kmax-kib"))spine_hi=((4*packets+4)/5)*WIRE;
 }
 x.set_ecn(leaf_lo,leaf_hi,spine_lo,spine_hi,ecn_pmax,ecn_seed);
 if(uet_ecn_profile){uint64_t packets=pretrim::network_bdp_wire_packets(WIRE);uint64_t lo=((packets+4)/5)*WIRE,hi=((4*packets+4)/5)*WIRE;x.set_ecn(lo,hi,lo,hi,1.0,ecn_seed);}
 x.set_fault_start(fault_start_us);x.set_healthy_start(healthy_start_us);x.set_gate_probe_active_spines(gate_probe_active_spines);
 x.set_background(background_senders,background_kib*KiB,background_source_rate);x.set_traffic_csv(traffic_csv_arg);x.run();
}






