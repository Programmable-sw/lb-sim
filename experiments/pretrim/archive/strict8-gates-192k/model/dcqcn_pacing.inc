// A QP owns at most one original packet awaiting actual NIC transmission.
// ACKs may wake the producer but cannot pre-book a train of future rate slots.
struct MlxPendingTx {shared_ptr<SimPacket> packet;bool retransmission;uint64_t generation;};
map<int,deque<MlxPendingTx>> mlx_pacing_queue;
map<int,shared_ptr<SimPacket>> mlx_nic_pending;
map<int,uint64_t> mlx_pacing_epoch,mlx_pacing_releases;
map<int,double> mlx_pacing_wait_sum,mlx_pacing_wait_max;
bool mlx_pacing_mode(int id)const{return dcqcn_pacing=="qp"&&(dcqcn_mlx_states.count(id)||dcqcn_states.count(id)||((independent_window_cc||hybrid_common_window_cc)&&artifact_qp(id)));}
bool mlx_pacing_busy(int id)const{
 auto it=mlx_pacing_queue.find(id);
 return mlx_nic_pending.count(id)||(it!=mlx_pacing_queue.end()&&!it->second.empty());
}
void mlx_pacing_pump(int id){
 if(!mlx_pacing_mode(id)||mlx_nic_pending.count(id))return;
 auto& queue=mlx_pacing_queue[id];
 if(queue.empty()){send_next(&flows[id],0);return;}
 double rate=min(flows[id].base_rate,flows[id].current_rate);
 uint32_t wire=nic_last_data_wire.count(id)?nic_last_data_wire.at(id):queue.front().packet->wire;
 auto due=pretrim::live_pacing_eligible_ps(nic_last_data_tx[id],ev.now(),rate,wire);
 uint64_t epoch=++mlx_pacing_epoch[id];
 LIGHT_TRACE("qp_pacing_wake","\"flow\":\""+flows[id].name+"\",\"eligible_us\":"+to_string(timeAsUs(due))+",\"rate_gbps\":"+to_string(rate));
 schedule(due,[this,id,epoch](){
  if(epoch!=mlx_pacing_epoch[id]||mlx_nic_pending.count(id)||mlx_pacing_queue[id].empty())return;
  auto item=mlx_pacing_queue[id].front();mlx_pacing_queue[id].pop_front();
  mlx_nic_pending[id]=item.packet;
  double wait=timeAsUs(ev.now())-item.packet->pacing_reserved_us;mlx_pacing_releases[id]++;mlx_pacing_wait_sum[id]+=wait;mlx_pacing_wait_max[id]=max(mlx_pacing_wait_max[id],wait);
  LIGHT_TRACE("qp_pacing_release","\"flow\":\""+flows[id].name+"\",\"psn\":"+to_string(item.packet->psn));
  if(!pacing_deliver(item.packet,item.retransmission,item.generation)){
   mlx_nic_pending.erase(id);schedule(ev.now(),[this,id](){mlx_pacing_pump(id);});
  }
 });
}
void mlx_pacing_enqueue(shared_ptr<SimPacket> p,bool retry,uint64_t generation){
 int id=p->flow;p->pacing_reservation_id=++pacing_reservation_serial;
 p->pacing_reserved_rate=min(flows[id].base_rate,flows[id].current_rate);p->pacing_reserved_us=timeAsUs(ev.now());
 mlx_pacing_queue[id].push_back({p,retry,generation});
 LIGHT_TRACE("qp_pacing_enqueue","\"flow\":\""+flows[id].name+"\",\"psn\":"+to_string(p->psn)+",\"retransmit\":"+(retry?"true":"false"));
 mlx_pacing_pump(id);
}
void mlx_pacing_source_done(shared_ptr<SimPacket> p){
 if(!p||!mlx_pacing_mode(p->flow))return;
 auto it=mlx_nic_pending.find(p->flow);
 if(it==mlx_nic_pending.end()||it->second!=p)return;
 int id=p->flow;mlx_nic_pending.erase(it);
 schedule(ev.now(),[this,id](){mlx_pacing_pump(id);});
}

void emit_dcqcn_pacing_summary(){
 if(dcqcn_pacing!="qp")return;
 for(auto& x:mlx_pacing_releases){int id=x.first;LIGHT_TRACE("dcqcn_pacing_summary","\"flow\":\""+flows[id].name+"\",\"releases\":"+to_string(x.second)+",\"pre_nic_wait_sum_us\":"+to_string(mlx_pacing_wait_sum[id])+",\"pre_nic_wait_max_us\":"+to_string(mlx_pacing_wait_max[id]));}
}
