// Read-only diagnostic: never schedules events or updates transport state.
map<string,int> bl_ids;
map<uint64_t,int> bl_psn_ids;
size_t bl_indexed=0;
void observe_blocked_long(simtime_picosec at,const string&e,const string&fields){
 if(!blocked_long_diagnostics)return;
 while(bl_indexed<flows.size()){bl_ids[flows[bl_indexed].name]=bl_indexed;++bl_indexed;}
 static const set<string> watched={"packet_send","pacing_reserve","pacing_dequeue","nic_pacing_wait","source_packet_tx","packet_hop_tx_start","rx_unique_admit","payload_deliver","application_available","nic_rx_consume","flow_progress","ack_arrive","nack_arrive","retransmit_tx","rate_change","flow_complete","trim","pretrim_fc_nack","pretrim_fc_ack","pretrim_fc_state","pretrim_fc_fast_unlock","pretrim_fc_tx","pretrim_fc_observed_tx","artifact_cwnd_block","window_block","send_eligibility_block","mp_available_window_block","unordered_descriptor_block"};
 if(!watched.count(e))return;
 int id=-1;string name=light_text(fields,"flow");auto named=bl_ids.find(name);
 uint64_t psn=fields.find("\"psn\":")!=string::npos?light_number(fields,"psn"):0;
 if(named!=bl_ids.end())id=named->second;
 if(e=="packet_send"&&id>=0&&flows[id].name.find("R-long-")==0)bl_psn_ids[psn]=id;
 if(id<0){auto i=bl_psn_ids.find(psn);if(i!=bl_psn_ids.end())id=i->second;}
 if(id<0&&e.find("pretrim_fc_")==0&&fields.find("\"src\":")!=string::npos){
  int src=light_number(fields,"src"),dst=light_number(fields,"dst");
  for(size_t i=0;i<flows.size();++i)if(flows[i].name.find("R-long-")==0&&flows[i].src==src&&flows[i].dst==dst){id=i;break;}
 }
 if(id<0||flows[id].name.find("R-long-")!=0)return;
 const auto&f=flows[id];string port="nic"+to_string(f.src)+"-leaf"+to_string(leaf_of_nic(f.src));
 auto pi=ports.find(port);uint64_t queued=0,total=0,qpsn=0;bool qr=false;
 if(pi!=ports.end()){total=pi->second.data.size();for(const auto&q:pi->second.data)if(q.source_packet&&q.source_packet->flow==id){if(!queued){qpsn=q.source_packet->psn;qr=q.source_packet->retransmit;}++queued;}}
 auto di=fc_domains.find({f.src,f.dst});const pretrim::PretrimDomain*d=di==fc_domains.end()?nullptr:&di->second;
 auto tx=nic_last_data_tx.find(id);uint64_t last=tx==nic_last_data_tx.end()?0:tx->second;
 double rate=qp_cc(id)=="dcqcn"?min(f.base_rate,f.current_rate):f.base_rate;
 uint64_t due=pretrim::live_pacing_eligible_ps(last,at,rate,nic_last_data_wire.count(id)?nic_last_data_wire.at(id):WIRE);
 auto fi=fc_fresh.find({f.src,f.dst});bool fresh=fi!=fc_fresh.end()&&fi->second==qpsn;
 cout<<fixed<<setprecision(6)<<"{\"time_us\":"<<timeAsUs(at)<<",\"event\":\"blocked_long_event\",\"kind\":\""<<e<<"\",\"flow\":\""<<f.name<<"\",\"src\":"<<f.src<<",\"dst\":"<<f.dst<<",\"protocol\":\""<<qp_protocol(id)<<"\",\"cc\":\""<<qp_cc(id)<<"\",\"generated\":"<<f.next_packet<<",\"acked\":"<<f.acked<<",\"outstanding\":"<<f.outstanding_psns.size()<<",\"rate_gbps\":"<<rate<<",\"base_rate_gbps\":"<<f.base_rate<<",\"next_pace_us\":"<<timeAsUs(f.next_pace)<<",\"live_due_us\":"<<timeAsUs(due)<<",\"nic_busy\":"<<(pi!=ports.end()&&pi->second.busy?"true":"false")<<",\"nic_busy_until_us\":"<<(pi!=ports.end()?timeAsUs(pi->second.tx_end):0)<<",\"source_queued\":"<<queued<<",\"source_all_queued\":"<<total<<",\"queued_psn\":"<<qpsn<<",\"queued_retransmit\":"<<(qr?"true":"false")<<",\"fc_state\":"<<(d?d->state:0)<<",\"fc_next_us\":"<<(d?timeAsUs(d->next):0)<<",\"fc_used\":"<<(d?d->used:0)<<",\"fc_quota\":"<<(d?d->quota:0)<<",\"queued_missing\":"<<(d&&d->missing.count(qpsn)?"true":"false")<<",\"queued_fresh\":"<<(fresh?"true":"false")<<",\"fc_missing\":"<<(d?d->missing.size():0)<<",\"data\":{"<<fields<<"}}\n";
}
