#include "glb_quality.h"
#include <cassert>
#include <cmath>
#include <iostream>
int main() {
    GlbQualityModel m;
    assert(m.level(.049)==0 && m.level(.05)==1 && m.level(.10)==2 && m.level(.20)==3);
    assert(!m.setThresholds({{.1,.1,.3}}));
    assert(!m.setThresholds({{.3,.2,.1}}));
    assert(!m.setThresholds({{.1,.2,INFINITY}}));
    const double denominator=20971520.+58288.;
    auto anchors=GlbQualityModel::calibratedThresholds(102400,409600,denominator,.2,.8);
    assert(m.setThresholds(anchors));
    assert(m.level(.2)==0 && m.level(anchors[0])==1 && m.level(anchors[1])==2 && m.level(anchors[2])==3);
    assert(std::abs(m.queueFraction(409600,denominator)-409600/denominator)<1e-12);
    m.queue_reference_bytes=409600;
    assert(m.queueFraction(102400,denominator)==.25);
    assert(m.queueFraction(409600,denominator)==1.0);
    assert(m.queueFraction(819200,denominator)==1.0);
    std::cout<<"PASS GLB legacy boundaries, physical anchors, configurable levels and queue reference\n";
}
