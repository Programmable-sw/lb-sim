#include "unordered_transport.h"
#include <cassert>
#include <map>
#include <memory>
#include <random>
#include <set>
#include <iostream>
struct Record {uint64_t psn,seq;};
int main(){
 std::mt19937_64 rng(41);
 for(unsigned trial=0;trial<3000;++trial){
  std::map<std::pair<int,uint64_t>,std::shared_ptr<Record>> originals;
  std::map<uint64_t,uint64_t> sequence;
  std::set<uint64_t> outstanding,physical;
  unsigned n=1+rng()%250;uint64_t psn=0;
  for(unsigned seq=0;seq<n;++seq){
   psn+=1+rng()%13;
   originals[{3,seq}]=std::make_shared<Record>(Record{psn,seq});sequence[psn]=seq;
   if(rng()%4)outstanding.insert(psn);
   if(rng()%3)physical.insert(psn); // Includes queued/untransmitted holes.
   originals[{99,seq}]=std::make_shared<Record>(Record{psn+100000,seq});
  }
  uint64_t echo_seq=rng()%n,echo=originals.at({3,echo_seq})->psn;
  uint64_t cumulative=rng()%(n+2),base=trial%17?64*(rng()%5):UINT64_MAX-32,mask=rng();
  std::set<uint64_t> reference,actual;
  for(auto p:outstanding)if(physical.count(p)&&(p==echo||pretrim::sack_confirms(sequence.at(p),cumulative,base,mask)))reference.insert(p);
  auto candidates=pretrim::unordered_ack_candidates(outstanding,originals,3,cumulative,echo,echo_seq,base,mask);
  for(auto p:candidates)if(outstanding.count(p)&&physical.count(p))actual.insert(p);
  assert(actual==reference);
 }
 std::cout<<"3000 indexed ACK candidate cases match the original full scan\n";
}
