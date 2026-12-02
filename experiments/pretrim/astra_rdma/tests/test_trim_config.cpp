#include "backend.h"
#include <cassert>
#include <stdexcept>
int main(){
 astra_rdma::BackendConfig c;c.validate_trim();
 for(auto p:{"off","fixed","rho","ingress","tx-margin"}){
  c.trim_policy=p;for(auto e:{"ideal","polled"}){c.trim_execution=e;c.validate_trim();}
 }
 for(const std::string policy : {"ingress0", "ingress1", "bad"}) {
  for(bool gated : {false, true}) {
   c.trim_policy=policy;
   c.trim_gated_ecn=gated;
   try { c.validate_trim(); assert(false && "unsupported trim policy accepted"); }
   catch(const std::invalid_argument& error) {
    assert(std::string(error.what()).find(policy)!=std::string::npos);
   }
  }
 }
 c.trim_policy="tx-margin";assert(c.effective_trim_margin_bytes()==256*1024);
 c.trim_policy="ingress";c.trim_gated_ecn=true;c.validate_trim();
 assert(c.effective_trim_margin_bytes()==192*1024);
 c.trim_margin_bytes=0;assert(c.effective_trim_margin_bytes()==0);
 c.trim_margin_bytes=32*1024;assert(c.effective_trim_margin_bytes()==32*1024);
 c.trim_gated_ecn=false;
 bool bad=false;
 c.trim_policy="rho";c.trim_rho=1;bad=false;
 try{c.validate_trim();}catch(const std::invalid_argument&){bad=true;}assert(bad);
 c.trim_rho=0.125;c.trim_poll_us=0.0000001;bad=false;
 try{c.validate_trim();}catch(const std::invalid_argument&){bad=true;}assert(bad);
 c.trim_poll_us=2;c.trim_read_delay_us=1e30;bad=false;
 try{c.validate_trim();}catch(const std::invalid_argument&){bad=true;}assert(bad);
}
