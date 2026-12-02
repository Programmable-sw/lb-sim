#include "message_matcher.h"
#include <cassert>
#include <stdexcept>
#include <vector>
using astra_rdma::MessageMatcher;
int main() {
    MessageMatcher m(8);
    int sends=0, receives=0;
    auto a=m.send(0,1,7,5000000000ULL,[&](){++sends;});
    m.recv(0,1,7,5000000000ULL,[&](){++receives;});
    m.received(a); assert(receives==1 && sends==0);
    m.received(a); assert(receives==1);
    m.sent(a); m.sent(a); assert(sends==1 && m.pending()==0);
    auto b=m.send(0,1,7,32,[&](){++sends;});
    m.sent(b); m.received(b); assert(receives==1 && m.pending()==1);
    m.recv(0,1,7,32,[&](){++receives;}); assert(m.pending()==0);
    std::vector<int> order;
    m.recv(0,1,7,32,[&](){order.push_back(1);});
    m.recv(0,1,7,32,[&](){order.push_back(2);});
    auto c=m.send(0,1,7,32,[](){});
    auto d=m.send(0,1,7,32,[](){});
    m.received(d); m.sent(d); m.received(c); m.sent(c);
    assert((order==std::vector<int>{2,1})); // identity, not completion order
    auto z=m.send(1,0,9,0,[](){});
    m.recv(1,0,9,0,[](){}); m.sent(z); m.received(z);
    assert(m.pending()==0);
    bool bad=false; try {m.sent(999);} catch(const std::out_of_range&){bad=true;}
    assert(bad);
    MessageMatcher capped(1); capped.send(0,1,0,1,[](){});
    bad=false; try {capped.send(0,1,0,1,[](){});} catch(const std::runtime_error&){bad=true;}
    assert(bad);
}
