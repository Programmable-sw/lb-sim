// Passive diagnostics, included only in the isolated single-flow build.
struct SfBin { double source_wire=0,source_payload=0,arrival_wire=0,arrival_payload=0,
    egress_wire=0,egress_payload=0,consume_memory=0,consume_payload=0; uint64_t ack=0,ce=0; };
map<int,SfBin> sf_bins;
bool sf_enabled=true;
void sf_service(double t,double duration,double bytes,double payload,int stream){
 if(!sf_enabled)return;
 const double end=t+duration;
 while(t<end-1e-10){int i=int(floor(t));double stop=min(end,double(i+1));
  double f=(stop-t)/duration;auto& b=sf_bins[i];
  if(stream==0){b.source_wire+=bytes*f;b.source_payload+=payload*f;}
  else {b.egress_wire+=bytes*f;b.egress_payload+=payload*f;}
  t=stop;
 }
}
void sf_hop(shared_ptr<SimPacket> p,const string& hop){
 if(p->header||!sf_enabled)return;
 if(hop=="nic0-leaf0")sf_service(timeAsUs(ev.now()),p->wire*8.0/400000.0,p->wire,p->payload,0);
 if(hop=="leaf7-nic56")sf_service(timeAsUs(ev.now()),p->wire*8.0/400000.0,p->wire,p->payload,1);
}
void sf_arrival(shared_ptr<SimPacket> p){
 if(!sf_enabled||p->header)return;auto& b=sf_bins[int(floor(timeAsUs(ev.now())))];
 b.arrival_wire+=p->wire;b.arrival_payload+=p->payload;
}
void sf_consume(shared_ptr<SimPacket> p){
 if(!sf_enabled)return;auto& b=sf_bins[int(floor(timeAsUs(ev.now())))];
 b.consume_memory+=p->memory;b.consume_payload+=p->payload;
}
void sf_feedback(bool ce){if(sf_enabled){auto& b=sf_bins[int(floor(timeAsUs(ev.now())))];++b.ack;b.ce+=ce;}}
void sf_sample(){
 if(!sf_enabled)return;
 uint64_t q=0,rx=0,pg=0,w=0,o=0;bool paused=false,nicpaused=false,pgpaused=false;
 auto qi=switch_queue_bytes.find("leaf7-nic56");if(qi!=switch_queue_bytes.end())q=qi->second;
 auto pi=data_port_paused.find("leaf7-nic56");if(pi!=data_port_paused.end())paused=pi->second;
 auto ni=endpoints.find(56);if(ni!=endpoints.end()){rx=ni->second.rx_bytes;nicpaused=ni->second.pfc;}
 int ingress=spine_ingress_base()+ecmp(0,56);
 auto sw=switch_pgs.find("leaf7");if(sw!=switch_pgs.end()){auto ii=sw->second.find(ingress);if(ii!=sw->second.end()){pg=ii->second.bytes;pgpaused=ii->second.xoff;}}
 uint64_t free=mmu_shared_capacity("leaf7")-mmu_shared_used("leaf7"),xoff=8192+free/16;
 if(!flows.empty()){w=artifact_cc_window(0);o=reps_mprdma_window_profile?artifact_dctcp.at(0)->accounted_bytes(flows[0].outstanding_bytes,flows[0].outstanding_psns.size()):flows[0].outstanding_bytes;}
 cout<<fixed<<setprecision(6)<<"{\"event\":\"sf_state\",\"time_us\":"<<timeAsUs(ev.now())
 <<",\"egress_bytes\":"<<q<<",\"rx_bytes\":"<<rx<<",\"pg\":"<<ingress<<",\"pg_bytes\":"<<pg
 <<",\"shared_free_bytes\":"<<free<<",\"shared_used_bytes\":"<<mmu_shared_used("leaf7")
 <<",\"xoff_bytes\":"<<xoff<<",\"xon_bytes\":"<<study_xon(xoff,study_hysteresis_bytes)
 <<",\"cwnd_bytes\":"<<w<<",\"outstanding_accounted_bytes\":"<<o
 <<",\"egress_paused\":"<<paused<<",\"nic_paused\":"<<nicpaused<<",\"pg_paused\":"<<pgpaused<<"}\n";
 if(ev.now()+timeFromUs(.25)<us(wiring_end_us)&&
   (flows.empty()||!flows[0].finish||ev.now()<flows[0].finish+timeFromUs(25.0)))
  schedule(ev.now()+timeFromUs(.25),[this](){sf_sample();});
}
void sf_emit(){
 if(!sf_enabled)return;
 for(auto& x:sf_bins){auto& b=x.second;
 cout<<fixed<<setprecision(9)<<"{\"event\":\"sf_rate_bin\",\"start_us\":"<<x.first<<",\"end_us\":"<<x.first+1
 <<",\"source_wire_bytes\":"<<b.source_wire<<",\"source_payload_bytes\":"<<b.source_payload
 <<",\"arrival_wire_bytes\":"<<b.arrival_wire<<",\"arrival_payload_bytes\":"<<b.arrival_payload
 <<",\"egress_wire_bytes\":"<<b.egress_wire<<",\"egress_payload_bytes\":"<<b.egress_payload
 <<",\"consume_memory_bytes\":"<<b.consume_memory<<",\"consume_payload_bytes\":"<<b.consume_payload
 <<",\"ack_count\":"<<b.ack<<",\"ce_ack_count\":"<<b.ce<<"}\n";}
}
