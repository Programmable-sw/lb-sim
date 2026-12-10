// Included inside Experiment only in the independent ASTRA model snapshot.
struct AstraMessage {
 uint64_t bytes=0,consumed=0;
 bool sent=false,received=false;
 function<void()> on_sent,on_received;
};
map<int,AstraMessage> astra_messages;
size_t astra_capacity=0;
int64_t astra_trace_message=-1;
int astra_trace_id=-1;
uint64_t astra_trace_last_cwnd=UINT64_MAX,astra_trace_last_flight=UINT64_MAX;
void astra_trace_window(){
 if(astra_trace_id<0)return;
 {
  int id=astra_trace_id;
  auto cw=artifact_cc_window(id),flight=flows[id].outstanding_bytes;
  if(cw==astra_trace_last_cwnd&&flight==astra_trace_last_flight)return;
  astra_trace_last_cwnd=cw;astra_trace_last_flight=flight;
  cout<<fixed<<setprecision(6)<<"{\"event\":\"straggler_window\",\"time_us\":"<<timeAsUs(ev.now())
   <<",\"message\":"<<astra_trace_message<<",\"cwnd_bytes\":"<<cw<<",\"inflight_bytes\":"<<flight<<"}\n";
 }
}
uint64_t astra_fixed_wire=0;
void astra_trace_tx(shared_ptr<SimPacket>p){
 if(lb=="fixed"){
  if(!local_to_leaf(*p)&&p->spine!=0)throw runtime_error("fixed data path changed");
  astra_fixed_wire+=p->wire;
 }
 if(astra_trace_message<0||flows[p->flow].name!="astra-"+to_string(astra_trace_message))return;
 cout<<fixed<<setprecision(6)<<"{\"event\":\"straggler_tx\",\"time_us\":"<<timeAsUs(ev.now())
  <<",\"message\":"<<astra_trace_message<<",\"payload_bytes\":"<<p->payload<<",\"wire_bytes\":"<<p->wire
  <<",\"psn\":"<<p->psn<<",\"attempt\":"<<p->attempt<<",\"retransmit\":"<<(p->retransmit?"true":"false")<<"}\n";
}
int astra_observed_nic=-1;
uint64_t astra_observe_end_us=0,astra_host_bytes=0;
void astra_snapshot(){
 if(astra_observed_nic<0)return;
 string owner="leaf"+to_string(leaf_of_nic(astra_observed_nic));
 string port=owner+"-nic"+to_string(astra_observed_nic);
 uint64_t free=mmu_shared_capacity(owner)-mmu_shared_used(owner);
 if(lb=="fixed"){
  uint64_t cwnd=0;double rate=0;
  for(size_t i=0;i<flows.size();++i){
   if(artifact_qp(i))cwnd+=artifact_cc_window(i);
   else rate+=dcqcn_mlx_states.at(i)->rate();
  }
  auto state=trim_observed.find(port);
  auto divisor=state!=trim_observed.end()&&state->second.paused?state->second.pause_alpha_divisor:0;
  if(tail_enabled())divisor=1;
  const uint64_t active_threshold=divisor?free/divisor:0;
  cout<<"{\"event\":\"fixed_sender_sample\",\"time_us\":"<<timeAsUs(ev.now())
      <<",\"wire_bytes\":"<<astra_fixed_wire<<",\"rate_gbps\":"<<rate<<",\"cwnd_bytes\":"<<cwnd
      <<",\"divisor\":"<<divisor<<",\"active_threshold_bytes\":"<<active_threshold
      <<",\"egress_shared_bytes\":"<<(tail_enabled()?to_string(tail_egress_shared(owner,port)):"null")
      <<",\"trims\":"<<trim_count<<"}\n";
 }
 auto endpoint=endpoints.find(astra_observed_nic);auto paused=data_port_paused.find(port);
 cout<<fixed<<setprecision(6)<<"{\"event\":\"astra_queue_sample\",\"time_us\":"<<timeAsUs(ev.now())
  <<",\"nic\":"<<astra_observed_nic<<",\"egress_bytes\":"<<special_q(port)
  <<",\"shared_free\":"<<free<<",\"xoff_bytes\":"<<(8192+free/16)
  <<",\"paused\":"<<((paused!=data_port_paused.end()&&paused->second)?"true":"false")
  <<",\"rx_bytes\":"<<(endpoint==endpoints.end()?0:endpoint->second.rx_bytes)
  <<",\"host_payload_bytes\":"<<astra_host_bytes<<",\"pgs\":[";
 auto pg=switch_pgs.find(owner);bool comma=false;
 if(pg!=switch_pgs.end())for(const auto&v:pg->second){if(comma)cout<<",";comma=true;
  cout<<"{\"ingress\":"<<v.first<<",\"bytes\":"<<v.second.bytes<<",\"headroom\":"<<v.second.headroom_used<<"}";}
 cout<<"]}\n";
}
void astra_observe(simtime_picosec at,const string&e,const string&f){
 if(astra_observed_nic<0)return;
 static const set<string> keep={"host_consume_rate","nic_pfc_xoff","nic_pfc_xon","NIC_PFC_RX","leaf_pfc_expire","PFC_TX","PFC_RX","upstream_pfc_expire","switch_mmu_xoff","switch_mmu_xon","trim_execution_sample","trim_execution_ingress_gate"};
 if(!keep.count(e))return;
 cout<<fixed<<setprecision(6)<<"{\"event\":\"astra_causal\",\"kind\":\""<<e<<"\",\"time_us\":"<<timeAsUs(at)<<(f.empty()?"":","+f)<<"}\n";
 if(e=="switch_mmu_xoff"&&light_text(f,"switch")=="leaf"+to_string(leaf_of_nic(astra_observed_nic))){
  astra_snapshot();int ingress=light_number(f,"ingress");
  map<string,uint64_t> resident;
  string owner="leaf"+to_string(leaf_of_nic(astra_observed_nic));
  for(const auto&port:ports)for(const auto&frame:port.second.data)
   if(frame.owner==owner&&frame.ingress==ingress)resident[port.first]+=frame.memory;
  cout<<"{\"event\":\"astra_xoff_residents\",\"time_us\":"<<timeAsUs(at)<<",\"ingress\":"<<ingress<<",\"egresses\":{";
  bool comma=false;for(const auto&v:resident){if(comma)cout<<",";comma=true;cout<<"\""<<v.first<<"\":"<<v.second;}cout<<"}}\n";
 }
}
void astra_sample_loop(){
 astra_snapshot();if(ev.now()+us(2)<=us(astra_observe_end_us))schedule(ev.now()+us(2),[this](){astra_sample_loop();});
}
void astra_sent(const FlowState& f){
 int id=&f-&flows[0];auto it=astra_messages.find(id);
 if(it==astra_messages.end())throw runtime_error("unknown ASTRA QP completion");
 auto& m=it->second;if(m.sent)throw runtime_error("duplicate ASTRA send completion");
 m.sent=true;auto fn=std::move(m.on_sent);schedule(ev.now(),std::move(fn));
}
void astra_consumed(const shared_ptr<SimPacket>& p){
 if(p->dst==astra_observed_nic)astra_host_bytes+=p->payload;
 auto& m=astra_messages.at(p->flow);m.consumed+=p->payload;
 if(m.consumed>m.bytes)throw runtime_error("ASTRA payload consumed twice");
 if(m.consumed==m.bytes){
  if(m.received)throw runtime_error("duplicate ASTRA receive completion");
  m.received=true;auto fn=std::move(m.on_received);schedule(ev.now(),std::move(fn));
 }
}
public:
void astra_set_trace_message(int64_t id){astra_trace_message=id;}
void astra_diagnostics(int nic,uint64_t until){
 astra_observed_nic=nic;astra_observe_end_us=until;
 if(nic>=0)schedule(ev.now(),[this](){astra_sample_loop();});
}
void astra_degrade(int nic,double rate,uint64_t start,uint64_t duration){
 auto change=[this,nic](double r){auto&e=endpoints[nic];e.consume_gbps=r;e.consuming=r>0;
  trace0("host_consume_rate","\"nic\":"+to_string(nic)+",\"rate_gbps\":"+to_string(r));start_endpoint_consume(nic);};
 schedule(us(start),[change,rate](){change(rate);});
 schedule(us(start+duration),[change](){change(400);});
}
void astra_initialize(size_t capacity){
 astra_capacity=capacity;flows.reserve(capacity);
 // Use the existing host-attachment/MMU path with 8 NICs per Leaf, OS1.
 topology_profile="leaf8x16";leaf_count=8;spine_count=8;nics_per_leaf=8;
 nic_count=64;leaf_physical_ports=16;spine_physical_ports=8;
 emit_resolved_config();emit_inventory();
 if(pretrim&&trim_execution_model=="polled")schedule(ev.now(),[this](){poll_trim_execution();});
}
void astra_submit(uint64_t token,int src,int dst,uint64_t bytes,function<void()> tx,function<void()> rx,int ops_key){
 if(src<0||src>=64||dst<0||dst>=64||src==dst||!bytes)throw runtime_error("invalid RDMA network message");
 if(flows.size()>=astra_capacity)throw runtime_error("RDMA QP history capacity exceeded");
 int id=flows.size();
 add_flow("astra-"+to_string(token),ROLE_HEALTHY,src,dst,leaf_of_nic(src)==leaf_of_nic(dst)?-1:ecmp(src,dst),0,ev.now(),400,bytes,0,ops_key);
 if(lb=="fixed")flows[id].feedback_spine=0;
 if(lb=="ops"&&ops_key>=0&&leaf_of_nic(src)!=leaf_of_nic(dst)){
  ops_entropy_states[id].reset(new pretrim::OpsRandomEntropy(seed,ops_key,src,dst));
 }
 AstraMessage m;m.bytes=bytes;m.on_sent=std::move(tx);m.on_received=std::move(rx);
 astra_messages.emplace(id,std::move(m));
 if(static_cast<int64_t>(token)==astra_trace_message)astra_trace_id=id;
 schedule(ev.now(),[this,id](){send_next(&flows.at(id),0);});
}
void astra_schedule(simtime_picosec at,function<void()> fn){schedule(at,std::move(fn));}
void astra_run(){while(ev.doNextEvent()){++light_dispatched_events;astra_trace_window();}astra_report();}
bool astra_valid()const{
 if(rx_accounting_violations||mmu_budget_violations||headroom_violations||serializer_overlap_violations||paused_tx_start_violations)return false;
 for(const auto& f:flows)if(f.acked!=f.packets||!f.outstanding_psns.empty())return false;
 for(const auto& m:astra_messages)if(!m.second.sent||!m.second.received)return false;
 for(const auto& c:endpoint_payload_capacity)if(c.second->used())return false;
 return receiver_unique_admitted==offered&&delivered==offered&&application_available==offered&&
  rx_metadata_budget.used()==0&&queued_frames==0&&inflight_frames==0&&physical==0&&rx_bytes==0&&
  control_process_enqueued==control_process_completed&&retrans_pending.empty()&&retrans_inflight.empty();
}
void astra_report(){emit_dcqcn_lb_summary();emit_unordered_summary();emit_receiver_audit();summary();emit_pause_summary();emit_light_summary();}
private:
