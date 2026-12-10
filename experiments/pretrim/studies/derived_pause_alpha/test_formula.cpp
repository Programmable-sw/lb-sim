#include "formula.h"

#include <cassert>
#include <cstdint>
#include <limits>

int main() {
    using derived_alpha::select;
    using derived_alpha::threshold;
    constexpr std::uint64_t C = 18481152, G = 196608;
    const auto early = select(C, 24900, 20750, 1160070, G);
    assert(early.additional == 887258 && early.queue_cap == 912158);
    assert(early.numerator == 1 && early.denominator == 32);
    assert(threshold(C, 1, 16) > early.queue_cap);
    assert(threshold(C, early.numerator, early.denominator) <= early.queue_cap);
    // Sixteen new Shared bytes through the limiting PG raise Q by 16 and lower XOFF by one.
    const auto same_path = select(C, 24900 + 16, 20750 + 16, 1160070 - 1, G);
    assert(same_path.queue_cap == early.queue_cap);
    assert(same_path.additional + 16 == early.additional);
    // Extra Shared use solely by unrelated queues tightens the upper bound.
    assert(select(C, 24900, 20750, 1160070 - 17, G).queue_cap < early.queue_cap);
    const auto late = select(C, 560250, 132800, 1118284, G);
    assert(late.additional == 742471 && late.queue_cap == 1302721);
    assert(late.numerator == 1 && late.denominator == 16);
    assert(select(C, C / 2, 500, 400, G).numerator == 0);
    assert(select(C, C / 2, 500, G + 500, G).numerator == 0);
    assert(select(C, C / 2, 500, G + 501, G).numerator == 0);
    assert(select(C, 0, 0, G + 17, G).numerator == 0);
    for (std::uint64_t gap = 0; gap < 512; ++gap) {
        const auto b = select(C, 0, 0, G + gap, G).additional;
        assert(b + (b + 15) / 16 <= gap);
        assert(b + 1 + (b + 16) / 16 > gap);
        // All initial residues of floor(F/16), including the worst alignment.
        for (std::uint64_t residue = 0; residue < 16; ++residue) {
            const std::uint64_t free = 4096 + residue;
            const auto xoff_loss = free / 16 - (free - b) / 16;
            assert(b + xoff_loss <= gap);
        }
    }
    constexpr std::uint64_t pool = 128 * 1024;
    unsigned last_num = 0, last_den = 1;
    for (int exponent = -7; exponent <= 3; ++exponent) {
        const unsigned n = exponent > 0 ? 1u << exponent : 1;
        const unsigned d = exponent < 0 ? 1u << -exponent : 1;
        const std::uint64_t boundary = pool * n / d;
        const auto exact = select(pool, boundary - 16, 0, G + 17, G);
        assert(exact.queue_cap == boundary && exact.numerator == n && exact.denominator == d);
        const auto below = select(pool, boundary - 17, 0, G + 17, G);
        assert(below.numerator == last_num && below.denominator == last_den);
        last_num = n;
        last_den = d;
    }
    assert(threshold(1001, 1, 8) == 125);
    assert(threshold(1001, 2, 1) == 2002);
    assert(threshold(C, 0, 1) == 0);
    assert(threshold(std::numeric_limits<std::uint64_t>::max(), 8, 1)
           == std::numeric_limits<std::uint64_t>::max());
}
