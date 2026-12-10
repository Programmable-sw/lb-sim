// Included inside Experiment. No receiver/switch state is read by this sender.
using FcKey=pair<int,int>;
map<FcKey,pretrim::PretrimDomain> fc_domains;
map<FcKey,uint64_t> fc_wake_generation,fc_wake_at,fc_fresh;
map<FcKey,simtime_picosec> fc_resume_first_tx,fc_resume_effective_tx,fc_resume_ack;
map<pair<uint64_t,uint64_t>,simtime_picosec> fc_diagnostic_transmissions;
uint64_t fc_new_blocks=0,fc_physical_blocks=0,fc_physical_retransmits=0,fc_physical_packets=0;
uint64_t fc_early_source_tx_violations=0;
uint64_t fc_extra_payload_bytes=0;
static constexpr uint64_t FC_EXTRA_BUDGET=303104;
FcKey fc_key(int id)const{return {flows[id].src,flows[id].dst};}
void fc_observe_hop(shared_ptr<SimPacket>p,const string&hop){
 if(!fc_recovery_diagnostics||(p->dst!=112&&p->dst!=113))return;
 bool source=hop=="nic"+to_string(p->src)+"-leaf"+to_string(leaf_of_nic(p->src));
 bool target=hop=="leaf"+to_string(leaf_of_nic(p->dst))+"-nic"+to_string(p->dst);
 if(!source&&!target)return;auto&f=flows[p->flow];auto it=fc_domains.find(fc_key(p->flow));
 LIGHT_TRACE("pretrim_fc_observed_tx","\"flow\":\""+f.name+"\",\"src\":"+to_string(p->src)+",\"dst\":"+to_string(p->dst)+",\"source\":"+(source?"true":"false")+",\"header\":"+(p->header?"true":"false")+",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"retransmit\":"+(p->retransmit?"true":"false")+",\"state\":"+to_string(it==fc_domains.end()?0:it->second.state)+",\"rate_gbps\":"+to_string(f.current_rate)+",\"outstanding\":"+to_string(f.outstanding_psns.size())+",\"cwnd_bytes\":"+to_string(artifact_qp(p->flow)?artifact_cc_window(p->flow):0));
}
string fc_fields(FcKey k,const pretrim::PretrimDomain&d)const{
 return "\"src\":"+to_string(k.first)+",\"dst\":"+to_string(k.second)+",\"state\":"+to_string(d.state)+",\"epoch\":"+to_string(d.epoch)+",\"base_rtt_us\":"+to_string(timeAsUs(d.base_rtt))+",\"interval_us\":"+to_string(timeAsUs(d.interval()))+",\"missing\":"+to_string(d.missing.size())+",\"quota\":"+to_string(d.quota);
}
void fc_kick(FcKey k){
 bool done=true;for(auto&f:flows)if(f.src==k.first&&f.dst==k.second&&f.start<=ev.now()){if(f.acked<f.packets)done=false;if(f.next_packet<f.packets)schedule(ev.now(),[this,&f](){send_next(&f,0);});}
 if(done){fc_domains[k].close(ev.now());fc_fresh.erase(k);}
 try_service("nic"+to_string(k.first)+"-leaf"+to_string(leaf_of_nic(k.first)));
}
void fc_arm(FcKey k){
 auto&d=fc_domains[k];if(d.normal()){fc_wake_at.erase(k);++fc_wake_generation[k];return;}
 uint64_t at=d.wake_at(ev.now());if(fc_wake_at.count(k)&&fc_wake_at[k]==at)return;
 fc_wake_at[k]=at;uint64_t gen=++fc_wake_generation[k];
 schedule(at,[this,k,gen](){if(fc_wake_generation[k]!=gen)return;fc_wake_at.erase(k);auto&d=fc_domains[k];
  uint64_t bdp=max<uint64_t>(2,pretrim::network_bdp_wire_packets(WIRE,d.base_rtt));
  auto old=d.state;d.tick(ev.now(),bdp);if(old!=d.state)LIGHT_TRACE("pretrim_fc_state",fc_fields(k,d));
  if(d.extra_due(ev.now())){string port="nic"+to_string(k.first)+"-leaf"+to_string(leaf_of_nic(k.first));LIGHT_TRACE("pretrim_fc_extra_due",fc_fields(k,d)+",\"source_busy\":"+(ports[port].busy?"true":"false")+",\"source_paused\":"+(data_port_paused[port]?"true":"false")+",\"queued_frames\":"+to_string(ports[port].data.size())+",\"budget_bytes\":"+to_string(fc_extra_payload_bytes));}
  fc_kick(k);fc_arm(k);
 });
}
bool fc_new_allowed(int id){
 if(!pretrim_fc_enabled)return true;if(ev.now()<flows[id].start)return false;auto k=fc_key(id);auto it=fc_domains.find(k);if(it==fc_domains.end()||it->second.normal())return true;
 auto&d=it->second;if(d.recovering()&&d.allow(ev.now(),0,false))return true;
 // Liveness fallback only when all known missing PSNs have been confirmed.
 if(d.state==pretrim::PretrimDomain::BACKPRESSURED&&d.missing.empty()&&ev.now()>=d.next&&!fc_fresh.count(k))return true;
 ++fc_new_blocks;return false;
}
void fc_reserve_new(shared_ptr<SimPacket>p){
 if(!pretrim_fc_enabled)return;auto k=fc_key(p->flow);auto it=fc_domains.find(k);
 if(it!=fc_domains.end()&&it->second.state==pretrim::PretrimDomain::BACKPRESSURED){fc_fresh[k]=p->psn;LIGHT_TRACE("pretrim_fc_fresh_fallback",fc_fields(k,it->second)+",\"psn\":"+to_string(p->psn));}
}
bool fc_packet_allowed(shared_ptr<SimPacket>p){
 if(!pretrim_fc_enabled||!p)return true;auto k=fc_key(p->flow);auto it=fc_domains.find(k);if(it==fc_domains.end())return true;
 auto&d=it->second;d.extra_budget_available=fc_extra_payload_bytes+p->payload<=FC_EXTRA_BUDGET;bool allowed=d.allow(ev.now(),p->psn,p->retransmit)||
  (d.state==pretrim::PretrimDomain::BACKPRESSURED&&ev.now()>=d.next&&fc_fresh.count(k)&&fc_fresh[k]==p->psn);
 if(!allowed)++fc_physical_blocks;return allowed;
}
void fc_source_tx(shared_ptr<SimPacket>p){
 event_source_tx(p);
 if(!pretrim_fc_enabled)return;if(ev.now()<flows[p->flow].start)++fc_early_source_tx_violations;++fc_physical_packets;if(p->retransmit)++fc_physical_retransmits;
 auto k=fc_key(p->flow);auto it=fc_domains.find(k);if(it==fc_domains.end())return;
 // Passive diagnostics only: these timestamps never influence gate decisions.
 if(it->second.activations&&ev.now()>=us(fault_start_us+pause_duration_us)&&!fc_resume_ack.count(k)){
  if(!fc_resume_first_tx.count(k))fc_resume_first_tx[k]=ev.now();
  fc_diagnostic_transmissions[{p->psn,p->attempt}]=ev.now();
 }
 auto&d=it->second;auto before=d.state;bool extra=d.state==pretrim::PretrimDomain::BACKPRESSURED&&d.extra_due(ev.now());
 if(extra){fc_extra_payload_bytes+=p->payload;LIGHT_TRACE("pretrim_fc_extra_tx",fc_fields(k,d)+",\"scheduled_us\":"+to_string(timeAsUs(d.extra_at))+",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"budget_bytes\":"+to_string(fc_extra_payload_bytes));}
 d.sent(ev.now(),p->psn,p->attempt,p->retransmit);fc_fresh.erase(k);
 if(!d.normal())LIGHT_TRACE("pretrim_fc_tx",fc_fields(k,d)+",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"retransmit\":"+(p->retransmit?"true":"false")+",\"probe\":"+(before==pretrim::PretrimDomain::BACKPRESSURED?"true":"false"));
 fc_arm(k);
}
void fc_nack_received(shared_ptr<SimPacket>p){
 if(!pretrim_fc_enabled||!p->pretrim_origin)return;auto&f=flows[p->flow];auto k=fc_key(p->flow);
 bool current=pretrim::nack_can_retire_attempt(f.outstanding_psns.count(p->psn),p->attempt,latest_retrans_attempt[p->psn]);
 if(!event_nack_gate(p,current))return;
 auto&d=fc_domains[k];d.extra_enabled=pretrim_fc_extra_probe;bool registered=d.extra_registered;bool extra_failed=d.extra_active&&d.probe_psn==p->psn&&d.probe_attempt==p->attempt;
 if(!d.nack(ev.now(),p->psn,p->attempt,current))return;
 if(!registered&&d.extra_registered){
  LIGHT_TRACE("pretrim_fc_extra_scheduled",fc_fields(k,d)+",\"start_us\":"+to_string(timeAsUs(d.extra_start))+",\"scheduled_us\":"+to_string(timeAsUs(d.extra_at))+",\"end_us\":"+to_string(timeAsUs(d.extra_end)));
  schedule(d.extra_at+1,[this,k](){auto&x=fc_domains[k];LIGHT_TRACE("pretrim_fc_extra_opportunity",fc_fields(k,x)+",\"scheduled_us\":"+to_string(timeAsUs(x.extra_at))+",\"sent\":"+to_string(x.extra_sent)+",\"budget_bytes\":"+to_string(fc_extra_payload_bytes));});
 }
 if(extra_failed)LIGHT_TRACE("pretrim_fc_extra_nack",fc_fields(k,d)+",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt));
 LIGHT_TRACE("pretrim_fc_nack",fc_fields(k,d)+",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt));fc_arm(k);
}
void fc_ack_received(shared_ptr<SimPacket>p){
 if(!pretrim_fc_enabled||p->header)return;auto k=fc_key(p->flow);auto&d=fc_domains[k];
 auto tx=fc_diagnostic_transmissions.find({p->psn,p->attempt});
 if(tx!=fc_diagnostic_transmissions.end()&&!fc_resume_ack.count(k)){fc_resume_effective_tx[k]=tx->second;fc_resume_ack[k]=ev.now();}
 if(!p->retransmit&&p->tx_time_ps<ev.now())d.observe_rtt(ev.now()-p->tx_time_ps);
 auto previous_extra_success=d.extra_success;
 if(d.ack(ev.now(),p->psn,p->attempt,pretrim_fc_fast_resume)){
  if(d.extra_success>previous_extra_success)LIGHT_TRACE("pretrim_fc_extra_ack",fc_fields(k,d)+",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt));
  LIGHT_TRACE("pretrim_fc_ack",fc_fields(k,d)+",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt));
  if(pretrim_fc_fast_resume)LIGHT_TRACE("pretrim_fc_fast_unlock",fc_fields(k,d)+",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt));
  schedule(ev.now(),[this,k](){fc_kick(k);fc_arm(k);});
 }
}
void fc_confirmed(int id,uint64_t psn){if(pretrim_fc_enabled)fc_domains[fc_key(id)].confirmed(psn);}
void emit_fc_summary(){
 emit_event_resume_summary();
 if(!pretrim_fc_enabled)return;
 if(pretrim_fc_extra_probe)LIGHT_TRACE("pretrim_fc_extra_summary","\"payload_bytes\":"+to_string(fc_extra_payload_bytes)+",\"budget_bytes\":"+to_string(FC_EXTRA_BUDGET));
 for(auto&item:fc_domains){auto k=item.first;auto&d=item.second;
  LIGHT_TRACE("pretrim_fc_domain_summary",fc_fields(k,d)+",\"activations\":"+to_string(d.activations)+",\"probes\":"+to_string(d.probes)+",\"probe_successes\":"+to_string(d.successes)+",\"probe_failures\":"+to_string(d.failures)+",\"probe_timeouts\":"+to_string(d.probe_timeouts)+",\"post_resume_first_tx_us\":"+to_string(fc_resume_first_tx.count(k)?timeAsUs(fc_resume_first_tx[k]):-1)+",\"post_resume_effective_tx_us\":"+to_string(fc_resume_effective_tx.count(k)?timeAsUs(fc_resume_effective_tx[k]):-1)+",\"post_resume_ack_us\":"+to_string(fc_resume_ack.count(k)?timeAsUs(fc_resume_ack[k]):-1)+",\"gate_duration_us\":"+to_string(timeAsUs(d.gated_time+(d.normal()?0:ev.now()-d.start))));
 }
 LIGHT_TRACE("pretrim_fc_summary","\"early_source_tx_violations\":"+to_string(fc_early_source_tx_violations)+",\"new_blocks\":"+to_string(fc_new_blocks)+",\"physical_blocks\":"+to_string(fc_physical_blocks)+",\"physical_data_packets\":"+to_string(fc_physical_packets)+",\"physical_retransmit_packets\":"+to_string(fc_physical_retransmits)+",\"backoff_max_rtts\":16,\"probe_timeout_us\":1000");
}
