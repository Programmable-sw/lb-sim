#include "../../src/trim_ecn.h"
#include <cassert>
int main(){
 for(bool enabled:{false,true})for(bool gate:{false,true})for(bool prior:{false,true})for(bool proposed:{false,true}){
  bool mark=pretrim::trim_ecn_local_mark(enabled,gate,proposed);
  assert(mark==(proposed&&!(enabled&&gate)));
  bool ce=prior||mark;
  assert(!prior||ce);
 }
 assert(pretrim::trim_ecn_local_mark(true,false,true));
}
