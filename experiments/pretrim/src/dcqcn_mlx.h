#ifndef PRETRIM_DCQCN_MLX_H
#define PRETRIM_DCQCN_MLX_H
#include <algorithm>
#include <cmath>
#include <cstdint>
namespace pretrim {
// State transitions follow HPCC's public Mellanox DCQCN implementation.
// Values below retain this project's parameters for controlled model ablations;
// they are NOT advertised as HPCC paper or NIC vendor default parameters.
struct DcqcnMlxConfig {
 double g=1.0/256, ai_gbps=5, hai_gbps=50, min_gbps=1, first_cnp_rate=1;
 double alpha_us=55, decrease_us=50, recovery_us=55, cnp_us=50;
 unsigned fast_cycles=5;
 bool clamp_target=false;
 double initial_gbps=0; // Zero preserves the historical line-rate start.
 bool nvidia=false;
 bool first_cnp_initialize=true; // Preserve historical mode; off uses ordinary alpha feedback.
 double alpha_initial_override=-1; // Optional normalized initial alpha, independent of first-CNP cut.
 double initial_alpha()const{return alpha_initial_override>=0?alpha_initial_override:(first_cnp_initialize?alpha_initial_fp/1024.:0);}
 unsigned alpha_initial_fp=1023, decrease_shift=11, min_dec_percent=95;
 uint64_t byte_reset=32767ULL*64;
 // User-facing selected profile; keep nvidia_barre() as the historical factory.
 static DcqcnMlxConfig selected_default(){
  auto c=nvidia_barre();c.ai_gbps=.020;c.hai_gbps=.050;
  c.recovery_us=30;c.cnp_us=1;c.decrease_us=4;
  c.alpha_initial_override=1;c.first_cnp_initialize=false;
  c.min_dec_percent=88;c.initial_gbps=30;return c;
 }
 static DcqcnMlxConfig nvidia_barre(){
  DcqcnMlxConfig c;c.nvidia=true;c.g=1.0/256;c.ai_gbps=.010;c.hai_gbps=.050;
  c.min_gbps=.001;c.alpha_us=1;c.decrease_us=2;c.recovery_us=50;c.cnp_us=2;
  c.fast_cycles=1;return c;
 }
};
class DcqcnMlxState {
 DcqcnMlxConfig c_; double line_,rate_,target_,alpha_=0;
 unsigned stage_=0;bool first_=true,alpha_cnp_=false,decrease_cnp_=false;
 unsigned timer_stage_=0,byte_stage_=0;
 uint64_t alpha_time_=0,last_cut_=0,sent_bytes_=0;
 bool target_dirty_=true, startup_recovery_=false;
 bool cut_seen_=false;
public:
 DcqcnMlxState(double line,const DcqcnMlxConfig& c):c_(c),line_(line),rate_(c.initial_gbps>0?std::min(line,c.initial_gbps):line),target_(rate_){if(c_.nvidia)alpha_=c_.initial_alpha();}
 bool on_cnp(){
  alpha_cnp_=decrease_cnp_=true;
  if(!first_)return false;
  first_=false;alpha_=1;alpha_cnp_=false;
  target_=rate_=rate_*c_.first_cnp_rate;return true;
 }
 void alpha_tick(){alpha_=(1-c_.g)*alpha_+(alpha_cnp_?c_.g:0);alpha_cnp_=false;}
 bool decrease_tick(){
  if(!decrease_cnp_)return false;
  if(c_.clamp_target||stage_!=0)target_=rate_;
  rate_=std::min(line_,std::max(c_.min_gbps,rate_*(1-alpha_/2)));
  stage_=0;decrease_cnp_=false;return true;
 }
 // Timestamp settlement: periods are [origin+kP, origin+(k+1)P).
 // Before first CNP no logical alpha clock runs. Idle periods are O(1).
 void advance_alpha(uint64_t now){
  if(first_)return;
  const uint64_t period=uint64_t(c_.alpha_us*1000000);
  const uint64_t n=(now-alpha_time_)/period;
  if(!n)return;
  alpha_=(1-c_.g)*alpha_+(alpha_cnp_?c_.g:0);
  if(n>1)alpha_*=std::pow(1-c_.g,double(n-1));
  alpha_cnp_=false;alpha_time_+=n*period;
 }
 bool awaiting_first_cnp()const{return first_;}
 bool on_cnp_at(uint64_t now){
  if(first_){first_=false;alpha_time_=now;alpha_=c_.initial_alpha();
   alpha_cnp_=decrease_cnp_=true;return c_.first_cnp_initialize && (!cut_seen_ || now-last_cut_>=uint64_t(c_.decrease_us*1000000))?cut_at(now):false;}
  advance_alpha(now);alpha_cnp_=decrease_cnp_=true;return false;
 }
 bool cut_at(uint64_t now){
  const double factor=std::max(1-alpha_*1024/std::pow(2.,c_.decrease_shift),c_.min_dec_percent/100.);
  const double next=std::min(line_,std::max(c_.min_gbps,rate_*factor));
  decrease_cnp_=false;
  if(next>=rate_)return false; // At minimum rate this is feedback, not another cut.
  if(c_.clamp_target||target_dirty_)target_=rate_;
  rate_=next;target_dirty_=false;last_cut_=now;cut_seen_=true;
  timer_stage_=byte_stage_=0;sent_bytes_=0;return true;
 }
 bool decrease_at(uint64_t now){
  advance_alpha(now);
  if(!decrease_cnp_||now-last_cut_<uint64_t(c_.decrease_us*1000000))return false;
  return cut_at(now);
 }
 // Caller has already qualified PSN/attempt and filtered duplicate feedback.
 // Share the CNP decrease clock, but do not synthesize a CNP or change alpha.
 bool nack_at(uint64_t now){
  if(cut_seen_&&now-last_cut_<uint64_t(c_.decrease_us*1000000))return false;
  const double next=std::max(c_.min_gbps,rate_*.5);
  if(next>=rate_)return false;
  if(target_dirty_)target_=rate_;
  rate_=next;target_dirty_=false;last_cut_=now;cut_seen_=true;
  startup_recovery_=true;timer_stage_=byte_stage_=stage_=0;sent_bytes_=0;
  return true;
 }
 // Local low-initial-rate extension: probe from actual first transmission.
 // Keep first-CNP alpha initialization independent of recovery activation.
 bool start_sending(){
  if(!c_.nvidia||c_.initial_gbps<=0||rate_>=line_||!first_||startup_recovery_)return false;
  startup_recovery_=true;return true;
 }
 bool note_sent_bytes(uint64_t bytes){
  if(!started())return false;
  sent_bytes_+=bytes;
  if(sent_bytes_<c_.byte_reset)return false;
  sent_bytes_-=c_.byte_reset;return true;
 }
 unsigned timer_stage()const{return timer_stage_;}
 unsigned byte_stage()const{return byte_stage_;}
 bool started()const{return startup_recovery_||!first_;}
 int recover(bool byte=false){
  if(c_.nvidia){
   unsigned& counter=byte?byte_stage_:timer_stage_;
   if(counter<=c_.fast_cycles)++counter;
   int phase=std::max(timer_stage_,byte_stage_)<c_.fast_cycles?0:
       (std::min(timer_stage_,byte_stage_)>c_.fast_cycles?2:1);
   if(phase)target_=std::min(line_,target_+(phase==1?c_.ai_gbps:c_.hai_gbps));
   rate_=std::min(line_,std::max(c_.min_gbps,(rate_+target_)/2));target_dirty_=true;return phase;
  }
  int phase=stage_<c_.fast_cycles?0:(stage_==c_.fast_cycles?1:2);
  if(phase)target_=std::min(line_,target_+(phase==1?c_.ai_gbps:c_.hai_gbps));
  rate_=std::min(line_,(rate_+target_)/2);++stage_;return phase;
 }
 double rate()const{return rate_;}double target()const{return target_;}double alpha()const{return alpha_;}
 unsigned stage()const{return stage_;}
};
}
#endif
