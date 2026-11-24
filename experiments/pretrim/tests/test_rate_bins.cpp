#include "diagnostic_rate_bins.h"
#include <cassert>
int main(){
 DiagnosticRateBins b;
 b.add(9.999,"test",4150,4086);
 b.add(10.0,"test",100,36);
 assert(b.bins.at({0,"test"}).wire==4150);
 assert(b.bins.at({1,"test"}).wire==100);
 assert(b.bins.at({0,"test"}).payload==4086);
 b.add(10.01,"test",4150,4086);
 assert(b.bins.at({1,"test"}).wire==4250);
 assert(b.bins.size()==2);
}
