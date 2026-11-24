#include "protocols.h"
#include <cassert>
#include <cmath>
int main() {
    pretrim::DcqcnState historical(400, 1.0/256, 5, 50, 5, 10485760, false);
    historical.on_cnp();
    assert(historical.current_rate()==399.21875);
    pretrim::DcqcnState s(400, .25, 5, 50, 5, 10485760);
    assert(s.alpha()==1);
    s.on_cnp();
    assert(s.current_rate()==200 && s.target_rate()==400 && s.alpha()==1);
    s.alpha_timer(false);
    assert(s.alpha()==.75);
    s.on_cnp();
    assert(s.current_rate()==125 && s.target_rate()==200 && s.alpha()==.8125);
    s.on_cnp();
    assert(s.current_rate()==74.21875 && s.target_rate()==125);
    for(int i=0;i<100;i++)s.on_cnp();
    assert(s.current_rate()==1);
}
