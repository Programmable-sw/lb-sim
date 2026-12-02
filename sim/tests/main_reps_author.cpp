#include <cassert>
#include <cstdlib>
#include "reps_artifact/freezing.h"
int main() {
    AuthorRepsLb p(8);
    p.processEv_freezing(101, AuthorRepsLb::PATH_GOOD, 0, 84);
    p.processEv_freezing(202, AuthorRepsLb::PATH_GOOD, 0, 84);
    assert(p.nextEntropy_freezing(65536) == 101);
    assert(p.nextEntropy_freezing(65536) == 202);
    p.buffer.setFrozenMode(true); p.buffer.can_exit_frozen_mode = 10;
    assert(p.nextEntropy_freezing(65536) == 101);
    assert(p.nextEntropy_freezing(65536) == 202);
    p.processEv_freezing(303, AuthorRepsLb::PATH_ECN, 11, 84);
    assert(!p.buffer.isFrozenMode() && p.buffer.isEmpty());
    assert(p.buffer.explore_counter == 84); // even marked feedback ends freezing
    std::srand(13); const uint16_t expected = std::rand() % 65536;
    std::srand(13); assert(p.nextEntropy_freezing(65536) == expected);
    assert(p.buffer.explore_counter == 83);
    p.processEv_freezing(404, AuthorRepsLb::PATH_NACK, 12, 84);
    assert(p.buffer.isEmpty());
    p.processEv_freezing(505, AuthorRepsLb::PATH_GOOD, 12, 84);
    assert(p.buffer.getSize() == 1);
}
