#include "backend.h"
#include <cassert>
#include <string>
#include <stdexcept>
int main(int argc,char** argv){
 astra_rdma::BackendConfig c;c.max_messages=3;
 c.max_payload_bytes=32768;
 bool local=argc>1&&std::string(argv[1])=="local";
 bool fault=argc>1&&std::string(argv[1])=="fault";
 if(fault){c.fault_nic=56;c.observe_nic=56;c.fault_start_us=1;c.fault_duration_us=10;c.observe_until_us=20;}
 if(argc>1&&!local&&!fault)c.diagnostic_impairment=argv[1];
 astra_rdma::Backend b(c);int tx=0,rx=0;
 if(local){
  b.submit(0,0,56,0,[&](){++tx;},[&](){++rx;});
  b.submit(1,0,0,100,[&](){++tx;},[&](){++rx;});
  b.run();assert(tx==2&&rx==2&&b.valid());return 0;
 }
 bool rejected=false;
 try{b.submit(99,0,56,32769,[](){},[](){});}catch(const std::runtime_error&){rejected=true;}
 assert(rejected);
 rejected=false;
 try{b.submit(99,64,64,0,[](){},[](){});}catch(const std::runtime_error&){rejected=true;}
 assert(rejected);
 b.submit(0,0,56,4097,[&](){++tx;b.submit(1,56,0,1,[&](){++tx;},[&](){++rx;});},[&](){++rx;});
 b.schedule_ns(100,[&](){b.submit(2,16,32,16385,[&](){++tx;},[&](){++rx;});});
 b.run();assert(tx==3&&rx==3&&b.valid());
}
