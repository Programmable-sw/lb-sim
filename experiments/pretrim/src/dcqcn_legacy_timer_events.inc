bool legacy_timer_active(int id){return dcqcn_states.count(id)&&flows[id].acked<flows[id].packets;}
void legacy_timer_cut_sync(int id){
 auto& f=flows[id];auto& s=*dcqcn_states[id];double old=f.current_rate;
 f.current_rate=s.current_rate();f.target_rate=s.target_rate();f.alpha=s.alpha();
 if(!f.low_rate&&f.current_rate<f.base_rate){f.low_rate=true;f.low_rate_start=ev.now();}
 rate_changes++;refresh_nic_pacing(f);
 LIGHT_TRACE("rate_change","\"flow\":\""+f.name+"\",\"old_gbps\":"+to_string(old)+",\"new_gbps\":"+to_string(f.current_rate)+",\"target_gbps\":"+to_string(f.target_rate)+",\"alpha\":"+to_string(f.alpha)+",\"reason\":\"cnp_cut_rate\"");
 uint64_t generation=++f.cnp_generation;
 schedule(ev.now()+timeFromUs(legacy_profile().recovery_us),[this,id,generation](){dcqcn_recovery_tick(id,generation);});
}
void legacy_timer_alpha_tick(int id){
 if(!legacy_timer_active(id))return;
 dcqcn_states[id]->independent_alpha_tick();flows[id].alpha=dcqcn_states[id]->alpha();
 LIGHT_TRACE("dcqcn_alpha_timer","\"flow\":\""+flows[id].name+"\",\"alpha\":"+to_string(flows[id].alpha));
 schedule(ev.now()+timeFromUs(1.0),[this,id](){legacy_timer_alpha_tick(id);});
}
void legacy_timer_decrease_tick(int id){
 if(!legacy_timer_active(id))return;
 if(dcqcn_states[id]->independent_decrease_tick())legacy_timer_cut_sync(id);
 schedule(ev.now()+timeFromUs(4.0),[this,id](){legacy_timer_decrease_tick(id);});
}
void legacy_timer_cnp(int id){
 if(!legacy_timer_active(id))return;
 if(dcqcn_states[id]->on_timer_cnp()){
  legacy_timer_cut_sync(id);
  schedule(ev.now()+timeFromUs(1.0),[this,id](){legacy_timer_alpha_tick(id);});
  schedule(ev.now()+timeFromUs(4.0)+timeFromNs(1.0),[this,id](){legacy_timer_decrease_tick(id);});
 }
}
