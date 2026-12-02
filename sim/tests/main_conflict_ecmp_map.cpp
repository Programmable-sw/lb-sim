#include <cstdlib>
#include <iostream>
#include "datacenter/fat_tree_switch.h"
// Usage: flow_id entropy salt n. This matches source-leaf ECMP in a two-tier
// topology only when the configured path entropy space equals n uplinks.
// It is not a general multi-tier/bundled FIB mapping oracle.
int main(int argc,char** argv) {
    if(argc!=5)return 2;
    uint32_t flow=std::strtoul(argv[1],NULL,10),entropy=std::strtoul(argv[2],NULL,10),salt=std::strtoul(argv[3],NULL,10),n=std::strtoul(argv[4],NULL,10);
    if(!n)return 2;
    std::cout<<freeBSDHash(flow,entropy%n,salt)%n<<'\n';
}
