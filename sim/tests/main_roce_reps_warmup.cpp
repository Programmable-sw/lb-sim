// -*- c-basic-offset: 4; indent-tabs-mode: nil -*-
#include <cstdlib>
#include <iostream>
#include <list>
#include <map>
#include <set>
#include <sstream>
#include <vector>

#define private public
#include "roce.h"
#undef private

#include "config.h"
#include "eventlist.h"
#include "network.h"

static void expect(bool condition, const char* message) {
    if (!condition) {
        std::cerr << message << std::endl;
        std::exit(1);
    }
}

int main() {
    Packet::set_packet_size(1000);
    EventList eventlist;

    RoceSrc::setLoadBalancing(RoceSrc::LB_REPS);
    RoceSrc::setPathEntropySize(1024);
    RoceSrc::setRepsBufferSize(8);
    RoceSrc::setRepsWarmupPkts(16);

    RoceSrc src(NULL, NULL, eventlist, speedFromMbps((uint64_t)100000));
    src._flow_started = true;
    src._state_send = RoceSrc::READY;
    src.reset_reps_buffer();
    expect(src._reps_lb->buffer.explore_counter == 0,
           "local NS-3 REPS must start in ordinary cache/random mode");

    src._reps_lb->buffer.add(0);

    srandom(1);
    uint32_t first = src.choose_path(Packet::PRIO_LO, false);
    expect(first == 0,
           "local NS-3 REPS must consume an available clean EV immediately");
    expect(src._reps_lb->buffer.getNumberFreshEntropies() == 0,
           "initial REPS selection must consume the oldest clean EV");
    return 0;
}
