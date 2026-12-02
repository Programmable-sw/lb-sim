uint64_t mlx_ack_ce_count=0,mlx_nack_ce_count=0;
map<int,unique_ptr<pretrim::DcqcnMlxState>> dcqcn_mlx_states;
map<int,uint64_t> mlx_recovery_epoch,mlx_cnp_count,mlx_cut_count;
map<int,uint64_t> mlx_valid_nack_count,mlx_nack_cut_count;
map<int,double> mlx_min_rate;
map<int,simtime_picosec> nvidia_recovery_due,nvidia_last_cnp_wire;
map<int,shared_ptr<SimPacket>> nvidia_np_pending;
map<int,bool> nvidia_np_armed;
// A pending CE survives NP suppression; one trailing CNP, not a debt per packet.
void nvidia_np_flush(int id){
 nvidia_np_armed[id]=false;
 if(!mlx_active(id)){nvidia_np_pending.erase(id);return;}
 auto it=nvidia_np_pending.find(id);if(it==nvidia_np_pending.end())return;
 auto p=it->second;nvidia_np_pending.erase(it);last_cnp[id]=ev.now();send_cnp(p);
}
void nvidia_np_ce(shared_ptr<SimPacket> p){
 int id=p->flow;if(!mlx_active(id))return;
 auto interval=timeFromUs(dcqcn_mlx_config.cnp_us);
 if(!last_cnp.count(id)||ev.now()>=last_cnp[id]+interval){
  // Boundary CE and a pending flush coalesce independently of insertion order.
  nvidia_np_pending.erase(id);last_cnp[id]=ev.now();send_cnp(p);return;
 }
 nvidia_np_pending[id]=p;
 if(!nvidia_np_armed[id]){nvidia_np_armed[id]=true;
  schedule(last_cnp[id]+interval,[this,id](){
   if(last_cnp.count(id)&&ev.now()<last_cnp[id]+timeFromUs(dcqcn_mlx_config.cnp_us)){
    nvidia_np_armed[id]=false;
    auto it=nvidia_np_pending.find(id);if(it!=nvidia_np_pending.end())nvidia_np_ce(it->second);
   }else nvidia_np_flush(id);
  });
 }
}
void nvidia_recovery_arm(int id){
 uint64_t epoch=++mlx_recovery_epoch[id];
 nvidia_recovery_due[id]=ev.now()+timeFromUs(dcqcn_mlx_config.recovery_us);
 schedule(nvidia_recovery_due[id],[this,id,epoch](){mlx_recover_tick(id,epoch);});
}
void nvidia_source_tx(shared_ptr<SimPacket> p){
 int id=p->flow;if(dcqcn_model!="nvidia-barre"||!mlx_active(id))return;
 auto& s=*dcqcn_mlx_states[id];
 if(s.start_sending())nvidia_recovery_arm(id);
 if(!s.started())return;
 // Timer first when byte threshold and timer have an identical timestamp.
 if(nvidia_recovery_due[id]<=ev.now())mlx_recover_tick(id,mlx_recovery_epoch[id]);
 if(s.note_sent_bytes(p->wire)){
  s.advance_alpha(ev.now());int phase=s.recover(true);
  mlx_sync(id,phase==0?"byte_fast_recovery":phase==1?"byte_active_increase":"byte_hyper_increase");
 }
}
bool mlx_active(int id){return dcqcn_mlx_states.count(id)&&flows[id].acked<flows[id].packets;}
void mlx_nack_feedback(shared_ptr<SimPacket> p){
 int id=p->flow;
 if(!mlx_active(id)||qp_lb(id)!="ecmp"||
    !pretrim::nack_can_retire_attempt(flows[id].outstanding_psns.count(p->psn),p->attempt,latest_retrans_attempt[p->psn]))return;
 const bool cut=dcqcn_mlx_states[id]->nack_at(ev.now());
 mlx_valid_nack_count[id]++;
 LIGHT_TRACE("dcqcn_nack_feedback","\"flow\":\""+flows[id].name+"\",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"cut\":"+(cut?"true":"false"));
 if(cut){mlx_nack_cut_count[id]++;mlx_sync(id,"nack_half_rate");nvidia_recovery_arm(id);}
}
void mlx_sync(int id,const char*reason){
 auto& f=flows[id];auto& s=*dcqcn_mlx_states[id];double old=f.current_rate;
 f.current_rate=s.rate();f.target_rate=s.target();f.alpha=s.alpha();
 if(!mlx_min_rate.count(id))mlx_min_rate[id]=f.base_rate;
 mlx_min_rate[id]=min(mlx_min_rate[id],f.current_rate);
 if(old!=f.current_rate){
  if(!f.low_rate&&f.current_rate<f.base_rate){f.low_rate=true;f.low_rate_start=ev.now();}
  if(f.low_rate&&f.current_rate>=f.base_rate){f.low_rate_total+=ev.now()-f.low_rate_start;f.low_rate=false;}
  rate_changes++;refresh_nic_pacing(f);if(mlx_pacing_mode(id))mlx_pacing_pump(id);
 }
 LIGHT_TRACE("rate_change","\"flow\":\""+f.name+"\",\"old_gbps\":"+to_string(old)+",\"new_gbps\":"+to_string(f.current_rate)+",\"target_gbps\":"+to_string(f.target_rate)+",\"alpha\":"+to_string(f.alpha)+",\"reason\":\""+reason+"\"");
}
void mlx_alpha_tick(int id){
 if(!mlx_active(id))return;
 dcqcn_mlx_states[id]->alpha_tick();flows[id].alpha=dcqcn_mlx_states[id]->alpha();
 LIGHT_TRACE("dcqcn_alpha_timer","\"flow\":\""+flows[id].name+"\",\"alpha\":"+to_string(flows[id].alpha));
 schedule(ev.now()+timeFromUs(dcqcn_mlx_config.alpha_us),[this,id](){mlx_alpha_tick(id);});
}
void mlx_recover_tick(int id,uint64_t epoch){
 if(!mlx_active(id)||epoch!=mlx_recovery_epoch[id])return;
 if(dcqcn_model=="nvidia-barre"){
  if(ev.now()<nvidia_recovery_due[id])return;
  dcqcn_mlx_states[id]->advance_alpha(ev.now());
  nvidia_recovery_due[id]=ev.now()+timeFromUs(dcqcn_mlx_config.recovery_us);
 }
 schedule(ev.now()+timeFromUs(dcqcn_mlx_config.recovery_us),[this,id,epoch](){mlx_recover_tick(id,epoch);});
 int phase=dcqcn_mlx_states[id]->recover();mlx_sync(id,phase==0?"timer_fast_recovery":phase==1?"timer_active_increase":"timer_hyper_increase");
}
void mlx_decrease_tick(int id){
 if(!mlx_active(id))return;
 schedule(ev.now()+timeFromUs(dcqcn_mlx_config.decrease_us),[this,id](){mlx_decrease_tick(id);});
 if(dcqcn_model=="nvidia-barre"?dcqcn_mlx_states[id]->decrease_at(ev.now()):dcqcn_mlx_states[id]->decrease_tick()){
  mlx_cut_count[id]++;mlx_sync(id,"cnp_cut_rate");if(dcqcn_model=="nvidia-barre"){nvidia_recovery_arm(id);return;}uint64_t epoch=++mlx_recovery_epoch[id];
  schedule(ev.now()+timeFromUs(dcqcn_mlx_config.recovery_us),[this,id,epoch](){mlx_recover_tick(id,epoch);});
 }
}
void mlx_cnp(int id){
 // Match upstream QP teardown: delayed feedback cannot revive completed QPs.
 if(!mlx_active(id))return;
 mlx_cnp_count[id]++;
 if(dcqcn_model=="nvidia-barre"){
  const bool first=dcqcn_mlx_states[id]->awaiting_first_cnp();
  if(dcqcn_mlx_states[id]->on_cnp_at(ev.now())){
   mlx_cut_count[id]++;mlx_sync(id,"first_cnp");nvidia_recovery_arm(id);
  }
  if(first)schedule(ev.now()+timeFromUs(dcqcn_mlx_config.decrease_us),[this,id](){mlx_decrease_tick(id);});
  return;
 }
 if(dcqcn_mlx_states[id]->on_cnp()){
  mlx_sync(id,"first_cnp");
  schedule(ev.now()+timeFromUs(dcqcn_mlx_config.alpha_us),[this,id](){mlx_alpha_tick(id);});
  // Upstream adds 1 ns so coincident alpha/decrease ticks observe updated alpha.
  schedule(ev.now()+timeFromUs(dcqcn_mlx_config.decrease_us)+timeFromNs(1),[this,id](){mlx_decrease_tick(id);});
 }
}
// Feedback is per received control packet, independent of SACK range expansion.
void mlx_packet_feedback(shared_ptr<SimPacket> p,bool nack){
 if(dcqcn_feedback!="ack-ce"||!p->ecn||!dcqcn_mlx_states.count(p->flow))return;
 if(nack)mlx_nack_ce_count++;else mlx_ack_ce_count++;
 LIGHT_TRACE(nack?"dcqcn_nack_ce_feedback":"dcqcn_ack_ce_feedback","\"flow\":\""+flows[p->flow].name+"\",\"psn\":"+to_string(p->psn));
 mlx_cnp(p->flow);
}
void emit_dcqcn_mlx_summary(){
 for(auto& x:dcqcn_mlx_states){int id=x.first;
  cout<<"{\"event\":\"dcqcn_nack_summary\",\"flow\":\""<<flows[id].name
   <<"\",\"valid_nacks\":"<<mlx_valid_nack_count[id]<<",\"half_rate_cuts\":"<<mlx_nack_cut_count[id]
   <<",\"decrease_interval_us\":"<<dcqcn_mlx_config.decrease_us<<"}\n";
 }
 for(auto& x:ecn_port_stats){auto& v=x.second;cout<<"{\"event\":\"ecn_port_summary\",\"port\":\""<<x.first<<"\",\"decisions\":"<<v.decisions<<",\"below_min\":"<<v.below_min<<",\"ramp\":"<<v.ramp<<",\"above_max\":"<<v.above_max<<",\"local_marks\":"<<v.local_marks<<",\"new_ce_marks\":"<<v.new_ce_marks<<",\"queue_sample_sum_bytes\":"<<v.qsum<<",\"queue_sample_max_bytes\":"<<v.qmax<<"}\n";}

 if(dcqcn_model=="nvidia-barre"){
  LIGHT_TRACE("dcqcn_nvidia_summary","\"dce_tcp_g\":"+to_string((1-dcqcn_mlx_config.g)*1024)+",\"initial_alpha_fp\":"+to_string(dcqcn_mlx_config.initial_alpha()*1024)+",\"rpg_gd\":"+to_string(dcqcn_mlx_config.decrease_shift)+",\"min_dec_percent\":"+to_string(dcqcn_mlx_config.min_dec_percent)+",\"byte_threshold_bytes\":"+to_string(dcqcn_mlx_config.byte_reset)+",\"alpha_execution\":\"lazy_timestamp\",\"first_cnp_fixed_rate_mbps\":0,\"cnp_scope\":\"per_qp\",\"byte_accounting\":\"data_wire_tx_including_retries\",\"recovery_boundary\":\"figure7_strict\"");
 }
 if(independent_window_cc){LIGHT_TRACE("window_cc_summary","\"cc\":\""+artifact_cc_name+"\",\"initial_window_packets\":50,\"initial_window_payload_bytes\":"+to_string(50*PAYLOAD)+",\"pacing\":\"qp_line_rate\",\"ecn_profile\":\""+string(uet_ecn_profile?"uet_bdp_rounded":"explicit")+"\"");return;}

 if(pretrim::is_legacy_dcqcn_profile(dcqcn_model)&&dcqcn_model!="legacy"&&dcqcn_model!="legacy-fixed"&&dcqcn_model!="legacy-hpcc-timers"){
  auto c=legacy_profile();
  LIGHT_TRACE("dcqcn_model_summary","\"model\":\""+dcqcn_model+"\",\"ecn_scope\":\""+string(source_leaf_ecn?"all_switch_egresses":"legacy_downstream_only")+"\",\"g\":0.00390625,\"ai_gbps\":"+to_string(c.ai)+",\"hai_gbps\":"+to_string(c.hai)+",\"fast_cycles\":"+to_string(c.fast_cycles)+",\"recovery_timer_us\":"+to_string(c.recovery_us)+",\"alpha_timer_us\":"+to_string(c.independent_timers?1.0:c.recovery_us)+",\"decrease_timer_us\":"+to_string(c.independent_timers?4:0)+",\"independent_alpha_timer\":"+(c.independent_timers?"true":"false")+",\"independent_decrease_timer\":"+(c.independent_timers?"true":"false")+",\"cnp_interval_us\":50,\"alpha_initial\":1,\"byte_trigger_enabled\":true,\"byte_threshold_bytes\":10485760");return;
 }

 if(dcqcn_model=="legacy-hpcc-timers"){
  LIGHT_TRACE("dcqcn_model_summary","\"model\":\"legacy-hpcc-timers\",\"ecn_scope\":\""+string(source_leaf_ecn?"all_switch_egresses":"legacy_downstream_only")+"\",\"alpha_timer_us\":1,\"decrease_timer_us\":4,\"g\":0.00390625,\"ai_gbps\":0.08,\"hai_gbps\":0.8,\"fast_cycles\":1,\"cnp_interval_us\":50,\"recovery_timer_us\":300,\"independent_alpha_timer\":true,\"independent_decrease_timer\":true,\"alpha_initial\":1,\"byte_trigger_enabled\":true,\"byte_threshold_bytes\":10485760");return;
 }

 if(dcqcn_model=="legacy"||dcqcn_model=="legacy-fixed"){
  LIGHT_TRACE("dcqcn_model_summary","\"model\":\""+dcqcn_model+"\",\"ecn_scope\":\""+string(source_leaf_ecn?"all_switch_egresses":"legacy_downstream_only")+"\",\"g\":0.00390625,\"ai_gbps\":5,\"hai_gbps\":50,\"cnp_interval_us\":50,\"recovery_timer_us\":55,\"independent_alpha_timer\":false,\"independent_decrease_timer\":false,\"alpha_initial\":"+string(dcqcn_model=="legacy-fixed"?"1":"0")+",\"byte_trigger_enabled\":true,\"byte_threshold_bytes\":10485760");return;
 }

 LIGHT_TRACE("dcqcn_model_summary","\"pacing\":\""+dcqcn_pacing+"\",\"feedback\":\""+dcqcn_feedback+"\",\"fast_cycles\":"+to_string(dcqcn_mlx_config.fast_cycles)+",\"min_gbps\":"+to_string(dcqcn_mlx_config.min_gbps)+",\"ack_ce_feedback\":"+to_string(mlx_ack_ce_count)+",\"nack_ce_feedback\":"+to_string(mlx_nack_ce_count)+",\"model\":\""+dcqcn_model+"\",\"ecn_scope\":\""+string(source_leaf_ecn?"all_switch_egresses":"legacy_downstream_only")+"\",\"g\":"+to_string(dcqcn_mlx_config.g)+",\"alpha_timer_us\":"+to_string(dcqcn_mlx_config.alpha_us)+",\"decrease_timer_us\":"+to_string(dcqcn_mlx_config.decrease_us)+",\"recovery_timer_us\":"+to_string(dcqcn_mlx_config.recovery_us)+",\"cnp_interval_us\":"+to_string(dcqcn_mlx_config.cnp_us)+",\"ai_gbps\":"+to_string(dcqcn_mlx_config.ai_gbps)+",\"hai_gbps\":"+to_string(dcqcn_mlx_config.hai_gbps)+",\"first_cnp_rate\":"+to_string(dcqcn_mlx_config.first_cnp_rate)+",\"clamp_target\":"+(dcqcn_mlx_config.clamp_target?"true":"false")+",\"byte_trigger_enabled\":"+((dcqcn_model=="legacy"||dcqcn_model=="nvidia-barre")?"true":"false"));
 for(auto& x:dcqcn_mlx_states){int id=x.first;LIGHT_TRACE("dcqcn_flow_summary","\"flow\":\""+flows[id].name+"\",\"cnp_received_active\":"+to_string(mlx_cnp_count[id])+",\"decrease_ticks_with_cnp\":"+to_string(mlx_cut_count[id])+",\"min_rate_gbps\":"+to_string(mlx_min_rate.count(id)?mlx_min_rate[id]:flows[id].base_rate));}
}
