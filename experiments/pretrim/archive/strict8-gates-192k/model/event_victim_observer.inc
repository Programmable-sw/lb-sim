// Read-only observer: no scheduling, packet mutation or protocol state changes.
map<string,int> vd_flow_ids;
map<uint64_t,int> vd_psn_ids;
set<pair<uint64_t,uint64_t>> vd_trimmed;
set<string> vd_ports;
size_t vd_indexed=0;
uint64_t vd_mmu_last=0;
bool vd_victim(int id)const{return id>=0&&flows[id].name.find("H-short-")==0&&flows[id].start==us(280);}
void vd_observe_mmu(const string&owner,bool force=false){
 if(!event_victim_diagnostics||owner!="leaf7"||ev.now()<us(230)||ev.now()>us(425)||(!force&&ev.now()-vd_mmu_last<timeFromNs(100)))return;
 vd_mmu_last=ev.now();uint64_t free=mmu_shared_capacity(owner)-mmu_shared_used(owner),xoff=8192+free/8;
 cout<<fixed<<setprecision(6)<<"{\"event\":\"event_victim_mmu\",\"time_us\":"<<timeAsUs(ev.now())<<",\"forced\":"<<(force?"true":"false")<<",\"shared_free\":"<<free<<",\"dynamic_xoff\":"<<xoff<<",\"pgs\":[";bool comma=false;
 auto pgs=switch_pgs.find(owner);if(pgs!=switch_pgs.end())for(auto&p:pgs->second){if(comma)cout<<",";comma=true;cout<<"{\"ingress\":"<<p.first<<",\"bytes\":"<<p.second.bytes<<",\"shared\":"<<p.second.shared_used<<",\"margin\":"<<((int64_t)xoff-(int64_t)p.second.bytes)<<"}";}
 cout<<"],\"egress\":[";comma=false;for(auto&p:switch_queue_bytes)if(p.first.find("leaf7-")==0){if(comma)cout<<",";comma=true;cout<<"{\"port\":\""<<p.first<<"\",\"bytes\":"<<p.second<<"}";}cout<<"]}\n";
}
void vd_observe(simtime_picosec at,const string&kind,const string&fields){
 if(!event_victim_diagnostics)return;
 if(kind=="switch_mmu_xoff"||kind=="switch_mmu_xon")vd_observe_mmu(light_text(fields,"switch"),true);
 while(vd_indexed<flows.size()){
  auto&f=flows[vd_indexed];vd_flow_ids[f.name]=vd_indexed;
  if(vd_victim(vd_indexed)){vd_ports.insert("nic"+to_string(f.src)+"-leaf"+to_string(leaf_of_nic(f.src)));vd_ports.insert("leaf"+to_string(leaf_of_nic(f.src))+"-spine"+to_string(f.spine));}
  ++vd_indexed;
 }
 uint64_t psn=light_number(fields,"psn"),attempt=light_number(fields,"attempt");int id=-1;auto named=vd_flow_ids.find(light_text(fields,"flow"));if(named!=vd_flow_ids.end())id=named->second;
 if(kind=="packet_send"&&id>=0)vd_psn_ids[psn]=id;
 if(id<0){auto p=vd_psn_ids.find(psn);if(p!=vd_psn_ids.end())id=p->second;}
 if(kind=="trim")vd_trimmed.insert({psn,attempt});
 bool window=at>=us(230)&&at<=us(425);string port=kind=="packet_hop_tx_start"?light_text(fields,"hop"):light_text(fields,"port");
 bool relevant=vd_ports.count(port)||port.find("leaf7-")==0||(port.find("spine")==0&&port.find("-leaf7")!=string::npos);
 if(window&&kind=="tx_start"&&relevant){cout<<fixed<<setprecision(6)<<"{\"event\":\"event_victim_port_service\",\"time_us\":"<<timeAsUs(at)<<","<<fields<<"}\n";}
 static const set<string> watched={"packet_send","pacing_reserve","pacing_dequeue","nic_pacing_wait","source_packet_tx","packet_hop_tx_start","rx_unique_admit","nic_rx_consume","ack_arrive","rate_change","ecn_mark","cnp_decision","cnp_send","cnp_arrive","flow_complete"};
 if(id<0||!watched.count(kind))return;
 bool selected=vd_victim(id)||(window&&(kind=="source_packet_tx"||(kind=="packet_hop_tx_start"&&relevant)));
 if(!selected)return;auto&f=flows[id];bool header=vd_trimmed.count({psn,attempt});uint64_t q=0;auto qi=switch_queue_bytes.find(port);if(qi!=switch_queue_bytes.end())q=qi->second;
 cout<<fixed<<setprecision(6)<<"{\"event\":\"event_victim_packet\",\"time_us\":"<<timeAsUs(at)<<",\"kind\":\""<<kind<<"\",\"flow\":\""<<f.name<<"\",\"src\":"<<f.src<<",\"dst\":"<<f.dst<<",\"header\":"<<(header?"true":"false")<<",\"queue_bytes_after\":"<<q<<",\"rate_gbps\":"<<f.current_rate<<",\"data\":{"<<fields<<"}}\n";
}
