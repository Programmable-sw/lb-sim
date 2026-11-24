#include "ingress_margin_threshold.h"
#include <cassert>
#include <iostream>
#include <stdexcept>
#include <vector>
int main(){
 using namespace pretrim;
 assert(ingress_margin_threshold(9000,50000)==400);
 assert(ingress_margin_threshold(9000,100000)==800);
 assert(ingress_margin_threshold(9000,150000)==1200);
 assert(ingress_margin_threshold(9000,200000)==1600);
 assert(ingress_margin_threshold(9000,250000)==2000);
 assert(ingress_margin_threshold(0,50000)==0);
 assert(ingress_margin_threshold(-100,250000)==0);
 assert(ingress_margin_threshold(1,250000)==0);
 std::vector<IngressMarginPg> pgs{{4,1000,false},{19,9800,false},{21,8500,true}};
 auto s=minimum_ingress_margin(10000,pgs);
 assert(s.ingress==19 && s.margin==200 && s.occupancy==9800 && s.any_xoff);
 assert(minimum_ingress_margin(10000,{}).margin==10000);
 assert(ingress_margin_trim(true,100,100,200)==false);
 assert(ingress_margin_trim(true,101,100,200)==true);
 assert(ingress_margin_trim(false,99999,100,0)==false);
 assert(ingress_margin_trim(true,0,100,0)==true);
 // Absolute cap: existing occupancy is compared, never added to K.
 assert(ingress_margin_trim(true,2000,100,ingress_margin_threshold(9000,250000)));
 for(unsigned r: {0u,1000000u}){
  bool caught=false;try{ingress_margin_threshold(9000,r);}catch(const std::invalid_argument&){caught=true;}
  assert(caught);
 }
 std::cout<<"ingress margin arithmetic and gating: PASS\n";
}
