// EventResume is opt-in. All remote effects traverse real control queues.
map<int,pretrim::ResumeEpisodes> event_tables;
pretrim::ResumeBatchClock event_batch_clock;
map<pair<int,int>,uint64_t> event_resume_sequences;
map<FcKey,pretrim::ResumeFence> event_fences;
map<FcKey,uint64_t> event_unlock_at,event_first_payload;
uint64_t event_generated=0,event_received=0,event_unlocked=0,event_ignored=0,event_hops=0,event_early_nacks=0,event_cancelled=0;
struct ResumeNotice{int src,dst,pg,spine;uint64_t episode,sequence,xon;};
string event_fields(const ResumeNotice&n)const{return "\"src\":"+to_string(n.src)+",\"dst\":"+to_string(n.dst)+",\"pg\":"+to_string(n.pg)+",\"episode\":"+to_string(n.episode)+",\"sequence\":"+to_string(n.sequence)+",\"xon_us\":"+to_string(timeAsUs(n.xon));}
void event_receive(ResumeNotice n){
 ++event_received;LIGHT_TRACE("pretrim_fc_resume_rx",event_fields(n));auto k=FcKey{n.src,n.dst};auto&f=event_fences[k];bool unlock=f.resume(n.episode,n.sequence);
 auto it=fc_domains.find(k);
 if(unlock&&it!=fc_domains.end()&&!it->second.normal()){
  auto&d=it->second;auto missing=d.missing.size();d.release_gate(ev.now());++event_unlocked;event_unlock_at[k]=ev.now();event_first_payload.erase(k);
  LIGHT_TRACE("pretrim_fc_resume_unlock",event_fields(n)+",\"missing_before\":"+to_string(missing)+",\"missing_after\":"+to_string(d.missing.size()));
  schedule(ev.now(),[this,k](){fc_kick(k);fc_arm(k);});
 }else{++event_ignored;LIGHT_TRACE("pretrim_fc_resume_ignored",event_fields(n));}
}
void event_resume_hop(ResumeNotice n,vector<string>path,size_t index){
 string port=path[index];transmit(port+"-control",64,[this,n,path,index](){
  if(index+1==path.size()){
   LIGHT_TRACE("pretrim_fc_resume_arrival",event_fields(n));process_nic_control(n.src,"pretrim_resume_receive",[this,n](){event_receive(n);});
  }else schedule(ev.now()+PIPELINE,[this,n,path,index](){event_resume_hop(n,path,index+1);});
 },-1,64,false,[this,n,port,index](){++event_hops;LIGHT_TRACE("pretrim_fc_resume_tx",event_fields(n)+",\"hop_index\":"+to_string(index)+",\"port\":\""+port+"\",\"wire_bytes\":64");});
}
void event_emit(int dst,int pg,uint64_t episode,uint64_t xon){
 auto&t=event_tables[leaf_of_nic(dst)];if(!t.can_resume(dst,pg,episode)){++event_cancelled;LIGHT_TRACE("pretrim_fc_resume_cancel","\"dst\":"+to_string(dst)+",\"episode\":"+to_string(episode));return;}
 auto records=t.take(ev.now(),dst,pg,episode);auto seq=++event_resume_sequences[{dst,pg}];
 for(auto&r:records){ResumeNotice n{r.src,dst,pg,r.spine,episode,seq,xon};++event_generated;LIGHT_TRACE("pretrim_fc_resume_generate",event_fields(n));
  int a=leaf_of_nic(dst),b=leaf_of_nic(r.src);vector<string>path;
  if(a!=b){path.push_back("leaf"+to_string(a)+"-spine"+to_string(r.spine));path.push_back("spine"+to_string(r.spine)+"-leaf"+to_string(b));}
  path.push_back("leaf"+to_string(b)+"-nic"+to_string(r.src));event_resume_hop(n,path,0);
 }
}
void event_batch_emit(int dst,int pg,uint64_t episode,uint64_t xon){
 int leaf=leaf_of_nic(dst);auto&t=event_tables[leaf];
 if(!t.can_resume(dst,pg,episode)){++event_cancelled;return;}
 auto records=t.take(ev.now(),dst,pg,episode);auto seq=++event_resume_sequences[{dst,pg}];
 for(auto&r:records){
  auto plan=event_batch_clock.plan(leaf,pg,dst,r.src,ev.now());
  ResumeNotice n{r.src,dst,pg,r.spine,episode,seq,xon};
  LIGHT_TRACE("pretrim_fc_resume_batch_plan",event_fields(n)+",\"batch\":"+to_string(plan.batch)+",\"base_us\":"+to_string(timeAsUs(plan.base))+",\"scheduled_us\":"+to_string(timeAsUs(plan.due)));
  schedule(plan.due,[this,n,plan,leaf,r](){
   auto&t=event_tables[leaf];
   if(!t.can_resume(n.dst,n.pg,n.episode)||ev.now()-r.last>=t.ttl){
    ++event_cancelled;LIGHT_TRACE("pretrim_fc_resume_batch_cancel",event_fields(n)+",\"batch\":"+to_string(plan.batch)+",\"scheduled_us\":"+to_string(timeAsUs(plan.due)));return;
   }
   ++event_generated;LIGHT_TRACE("pretrim_fc_resume_generate",event_fields(n));
   LIGHT_TRACE("pretrim_fc_resume_batch_emit",event_fields(n)+",\"batch\":"+to_string(plan.batch)+",\"scheduled_us\":"+to_string(timeAsUs(plan.due)));
   int b=leaf_of_nic(n.src);vector<string>path;
   if(leaf!=b){path.push_back("leaf"+to_string(leaf)+"-spine"+to_string(n.spine));path.push_back("spine"+to_string(n.spine)+"-leaf"+to_string(b));}
   path.push_back("leaf"+to_string(b)+"-nic"+to_string(n.src));event_resume_hop(n,path,0);
  });
 }
 // Even an empty episode establishes the common Leaf/PG origin.
 event_batch_clock.plan(leaf,pg,dst,0,ev.now());
}
void event_pfc_change(int dst,bool paused,bool was){
 if(!pretrim_event_resume)return;int pg=3;auto&t=event_tables[leaf_of_nic(dst)];auto episode=t.change(dst,pg,paused);
 if(paused==was)return;
 LIGHT_TRACE("pretrim_fc_resume_pfc_state","\"dst\":"+to_string(dst)+",\"pg\":3,\"paused\":"+(paused?"true":"false")+",\"episode\":"+to_string(episode));
 if(!paused){uint64_t xon=ev.now();if(pretrim_event_resume==1)event_emit(dst,pg,episode,xon);else if(pretrim_event_resume==3)event_batch_emit(dst,pg,episode,xon);else schedule(ev.now()+us(12),[this,dst,pg,episode,xon](){event_emit(dst,pg,episode,xon);});}
}
void event_record_trim(shared_ptr<SimPacket>p){
 if(!pretrim_event_resume||!p->pretrim_origin)return;auto&t=event_tables[leaf_of_nic(p->dst)];auto it=t.episodes.find({p->dst,3});if(it==t.episodes.end()||!it->second.paused)return;
 p->pretrim_episode=it->second.epoch;bool recorded=t.record(ev.now(),p->dst,3,p->src,p->spine);
 LIGHT_TRACE("pretrim_fc_resume_record","\"src\":"+to_string(p->src)+",\"dst\":"+to_string(p->dst)+",\"pg\":3,\"episode\":"+to_string(p->pretrim_episode)+",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"recorded\":"+(recorded?"true":"false"));
 // Cleanup has a real idle deadline, not only opportunistic access cleanup.
 uint64_t now=ev.now();int leaf=leaf_of_nic(p->dst);schedule(now+us(2000),[this,leaf](){event_tables[leaf].cleanup(ev.now());});
}
bool event_nack_gate(shared_ptr<SimPacket>p,bool current){
 if(!pretrim_event_resume||!p->pretrim_episode)return true;if(!current)return false;auto k=fc_key(p->flow);auto&f=event_fences[k];auto old=f.gate_episode;
 bool gate=f.nack(p->pretrim_episode);LIGHT_TRACE("pretrim_fc_resume_nack_epoch","\"src\":"+to_string(p->src)+",\"dst\":"+to_string(p->dst)+",\"episode\":"+to_string(p->pretrim_episode)+",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"gate\":"+(gate?"true":"false"));
 if(!gate){++event_early_nacks;return false;}if(old&&old!=f.gate_episode)fc_domains[k].release_gate(ev.now());return true;
}
void event_source_tx(shared_ptr<SimPacket>p){if(!pretrim_event_resume)return;auto k=fc_key(p->flow);if(event_unlock_at.count(k)&&!event_first_payload.count(k)&&fc_domains[k].normal()){event_first_payload[k]=ev.now();LIGHT_TRACE("pretrim_fc_resume_first_payload","\"src\":"+to_string(p->src)+",\"dst\":"+to_string(p->dst)+",\"flow\":\""+flows[p->flow].name+"\",\"psn\":"+to_string(p->psn)+",\"attempt\":"+to_string(p->attempt)+",\"unlock_us\":"+to_string(timeAsUs(event_unlock_at[k])));}}
void emit_event_resume_summary(){
 if(!pretrim_event_resume)return;uint64_t peak=0,overflow=0,expired=0,remaining=0;for(auto&x:event_tables){peak=max(peak,x.second.peak);overflow+=x.second.overflow;expired+=x.second.expired;remaining+=x.second.size();}
 LIGHT_TRACE("pretrim_fc_resume_summary","\"mode\":"+to_string(pretrim_event_resume)+",\"stable_window_us\":"+to_string(pretrim_event_resume==2?12:0)+",\"generated\":"+to_string(event_generated)+",\"received\":"+to_string(event_received)+",\"unlocked\":"+to_string(event_unlocked)+",\"ignored\":"+to_string(event_ignored)+",\"lost\":"+to_string(event_generated-event_received)+",\"hop_frames\":"+to_string(event_hops)+",\"hop_wire_bytes\":"+to_string(event_hops*64)+",\"table_peak_per_leaf\":"+to_string(peak)+",\"table_overflow\":"+to_string(overflow)+",\"table_expired\":"+to_string(expired)+",\"table_remaining\":"+to_string(remaining)+",\"cancelled\":"+to_string(event_cancelled)+",\"late_nack_no_regate\":"+to_string(event_early_nacks));
}
