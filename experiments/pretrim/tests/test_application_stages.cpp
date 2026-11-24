#include "application_stages.h"
#include <cassert>
#include <vector>
int main(){
 pretrim::ApplicationStages s;
 s.add(0,"A",0);s.add(1,"A",0);s.add(2,"A",1);s.add(3,"A",1);
 s.add(4,"B",0);s.add(5,"B",1);s.validate();
 assert(s.allowed(0)&&s.allowed(1)&&!s.allowed(2));
 assert(s.complete(0).empty());assert(s.complete(0).empty());
 assert(!s.allowed(2));
 auto b=s.complete(4);assert(b==std::vector<int>{5});assert(!s.allowed(2));
 auto a=s.complete(1);assert((a==std::vector<int>{2,3}));assert(s.allowed(2));
 assert(s.complete(1).empty());assert(s.complete(2).empty());assert(s.complete(3).empty());
 assert(s.allowed(99));
 bool caught=false;try{pretrim::ApplicationStages x;x.add(0,"A",1);x.validate();}catch(...){caught=true;}
 assert(caught);
}
