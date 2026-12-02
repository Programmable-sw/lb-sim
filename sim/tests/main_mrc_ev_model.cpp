#include <cassert>
#include "../mrc_ev_model.h"

int main() {
    MrcEncodedLayout small = mrc_encoded_layout(4, 64);
    assert(small.profile_capacity == 64);
    assert(small.active_evs == 64);
    assert(small.path_bits == 6);
    assert(small.alias_ratio == 16.0);
    for (uint32_t ev = 0; ev < small.active_evs; ++ev)
        assert(mrc_encoded_path(ev, small) == ev % 4);

    MrcEncodedLayout full = mrc_encoded_layout(64, 64);
    assert(full.profile_capacity == 64);
    assert(full.active_evs == 64);
    assert(full.path_bits == 6);
    assert(full.alias_ratio == 1.0);

    MrcEncodedLayout capped = mrc_encoded_layout(128, 64);
    assert(capped.active_evs == 64);
    assert(capped.alias_ratio == 0.5);
    return 0;
}
