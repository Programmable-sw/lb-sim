#include "waterline.h"
#include <cassert>

int main() {
    using collective_study::choose_level;
    constexpr unsigned long cap = 18481152;
    constexpr unsigned long guard = 192 * 1024;
    const auto dispersed = choose_level(cap, 568550, 103750, 1119069, guard);
    assert(dispersed.divisor == 16 && dispersed.spread && dispersed.room);
    assert(dispersed.extra_bytes == 586522 && dispersed.margin_cost == 623180);
    assert(choose_level(cap, 481400, 875650, 1019782, guard).divisor == 32);
    assert(choose_level(cap, 0, 0, 1163264, guard).divisor == 32);
    // A partially consumed wide allowance has to account for XOFF falling.
    const auto q = cap / 16 - 17;
    const auto peak = q / 2;
    assert(choose_level(cap,q,peak,peak+guard+19,guard).divisor == 16);
    assert(choose_level(cap,q,peak,peak+guard+18,guard).divisor == 32);
    assert(choose_level(cap,q,peak+1,peak+guard+100,guard).divisor == 32);
    assert(choose_level(cap,cap/16+300,0,guard,guard).divisor == 16);
    assert(choose_level(cap,cap/16+300,0,guard-1,guard).divisor == 32);
    assert(choose_level(cap,q,peak,peak-1,guard).divisor == 32);

    // At the same egress depth, either kind of extra ingress pressure can only
    // keep the current selection or tighten it. Test both directions separately.
    constexpr unsigned long step = 16 * 1024;
    for (unsigned long egress = 0; egress <= 2 * cap / 16; egress += step) {
        for (unsigned long ingress = 0; ingress <= cap / 16; ingress += step) {
            for (unsigned long free = 0; free <= cap; free += 256 * 1024) {
                const auto xoff = 8192 + free / 16;
                const auto original = choose_level(cap, egress, ingress, xoff, guard).divisor;
                const auto higher_pg = choose_level(cap, egress, ingress + step, xoff, guard).divisor;
                const auto lower_xoff = choose_level(cap, egress, ingress, xoff - 1, guard).divisor;
                assert(higher_pg >= original && lower_xoff >= original);
            }
        }
    }
}
