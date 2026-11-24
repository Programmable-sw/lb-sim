// Independent REPS routing with the existing DCQCN CNP/rate state machine.
// The legacy/artifact CC dispatch switch does not change this routing algorithm.
bool dcqcn_reps(int id) const {
 return qp_protocol(id)=="dcqcn" && qp_lb(id)=="reps";
}
void dcqcn_reps_init(int id) {
 if(!dcqcn_reps(id))return;
 artifact_random_state[id]=mix64(uint64_t(seed)^uint64_t(id)<<32^0x4152544946414354ULL);
 artifact_base_rtt[id]=pretrim::NETWORK_RTT_PS;
 artifact_reps[id].reset(new pretrim::ArtifactReps(8,pretrim::network_bdp_packets(PAYLOAD),artifact_reps_freeze_ps));
}
int dcqcn_reps_select(FlowState*f,string&source) {
 int id=f-&flows[0];int entropy=artifact_reps[id]->next(ev.now());
 bool reused=entropy>=0;if(!reused)entropy=artifact_random_entropy(id);
 artifact_last_entropy[id]=entropy;
 uint32_t salt=pretrim::ops_freebsd_hash(seed,f->src/16,0x4f505331u);
 source=reused?"dcqcn_reps_reuse":"dcqcn_reps_explore";
 return route_usable(pretrim::ops_freebsd_hash(id,entropy,salt)%spine_count);
}
void dcqcn_reps_feedback(shared_ptr<SimPacket>p) {
 int id=p->flow;
 if(!artifact_echoes.first_payload_echo(p->psn,true))return;
 uint64_t raw=ev.now()-p->tx_time_ps;
 if(raw&&raw<artifact_base_rtt[id]){
  artifact_base_rtt[id]=raw;
  artifact_reps[id]->set_bdp_packets(pretrim::network_bdp_packets(PAYLOAD,raw));
 }
 artifact_reps[id]->feedback(p->entropy,p->ecn,ev.now());
 LIGHT_TRACE("dcqcn_reps_feedback","\"flow\":\""+flows[id].name+"\",\"entropy\":"+to_string(p->entropy)+",\"ce\":"+(p->ecn?"true":"false"));
}
void emit_dcqcn_lb_summary() {
 uint64_t reuse=0,explore=0,freezes=0;
 for(size_t id=0;id<flows.size();++id)if(dcqcn_reps(id)){
  reuse+=artifact_reps[id]->reuse;explore+=artifact_reps[id]->random;freezes+=artifact_reps[id]->freeze_entries;
 }
 if(protocol=="dcqcn"&&!hybrid_qp_enabled&&!artifact_lb_enabled)
 LIGHT_TRACE("dcqcn_lb_summary","\"cc\":\""+string(independent_window_cc?artifact_cc_name:"dcqcn")+"\",\"lb\":\""+lb+"\",\"reps_cache_reuse\":"+to_string(reuse)+",\"reps_exploration\":"+to_string(explore)+",\"reps_freeze_entries\":"+to_string(freezes));
}
