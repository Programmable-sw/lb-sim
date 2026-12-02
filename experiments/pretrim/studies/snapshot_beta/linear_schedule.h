#pragma once
#include <algorithm>
#include <cassert>
#include <functional>
#include <vector>

// A pair starts when its source send and destination receive have both been posted.
class LinearSchedule {
 struct Rank { int sends=0, receives=0, active_tx=0, active_rx=0; };
 const int size, window;
 std::vector<Rank> ranks;
 std::vector<std::vector<unsigned>> posted;
 std::function<void(int,int)> launch;

 void post(int src,int dst,unsigned side) {
  auto& sides=posted[src][dst];
  assert(!(sides&side));
  sides|=side;
  if(sides==3)launch(src,dst);
 }
 void send(int src) {
  auto& r=ranks[src];
  if(r.sends==size-1)return;
  ++r.active_tx;
  post(src,(src+(++r.sends))%size,1);
 }
 void receive(int dst) {
  auto& r=ranks[dst];
  if(r.receives==size-1)return;
  ++r.active_rx;
  post((dst+size-(++r.receives))%size,dst,2);
 }
public:
 LinearSchedule(int size,int window,std::function<void(int,int)> launch)
  :size(size),window(window),ranks(size),posted(size,std::vector<unsigned>(size)),launch(launch) {}
 void start() {
  for(int rank=0;rank<size;++rank){
   for(int i=0;i<std::min(window,size-1);++i){receive(rank);send(rank);}
  }
 }
 void sent(int src) {assert(ranks[src].active_tx>0);--ranks[src].active_tx;send(src);}
 void received(int dst) {assert(ranks[dst].active_rx>0);--ranks[dst].active_rx;receive(dst);}
};
