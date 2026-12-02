#include "backend.h"
#include <cassert>
int main(int argc,char**argv){
 assert(argc==3||argc==4);astra_rdma::BackendConfig c;
 c.trim_gated_ecn=argc==4;
 c.trim_policy=argv[1];c.trim_execution=argv[2];c.fault_nic=56;c.consume_gbps=0;
 c.fault_start_us=1;c.fault_duration_us=80;c.observe_nic=56;c.observe_until_us=300;
 c.max_time_us=3000;c.max_messages=16;
 astra_rdma::Backend b(c);int tx=0,rx=0;
 for(int i=0;i<16;++i)b.submit(i,i,56,1048576,[&](){++tx;},[&](){++rx;});
 b.run();assert(tx==16&&rx==16&&b.valid());
}
