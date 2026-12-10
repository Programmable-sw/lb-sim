#include "../src/egress_shared_accounting.h"
#include <cassert>

int main() {
    // Both the egress charge and free pool change at admission; equality fits.
    assert(!pretrim::exceeds_tail_threshold(90, 100, 5));
    assert(pretrim::exceeds_tail_threshold(91, 100, 5));
    assert(pretrim::exceeds_tail_threshold(0, 1, 2));
    assert(!pretrim::exceeds_tail_threshold(0, 0, 0));

    // One PG sends to two egresses. Releasing the first egress drains
    // headroom first even though that headroom arrived on the second.
    pretrim::EgressPoolLabels pg;
    pg.enqueue("a", 4, 4, 0);
    pg.enqueue("b", 0, 0, 8);
    pg.release("a", 0, 0, 8);
    assert(pg.shared("a") == 0 && pg.shared("b") == 4);
    pg.release("b", 4, 4, 0);
    assert(pg.shared("b") == 0);
}
