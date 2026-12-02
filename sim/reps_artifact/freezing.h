// Ported from REPS_EuroSys_Artifact b751588745b57e8264ce22d9a40df67bdedd62c0.
// BSD-2-Clause; see LICENSE-Transport-WG.txt. Only transport-neutral LB callbacks
// are adapted: clock, entropy count, and BDP/MTU exploration count are inputs.
#ifndef HTSIM_AUTHOR_REPS_FREEZING_H
#define HTSIM_AUTHOR_REPS_FREEZING_H
#include <cstdlib>
#include "buffer_reps.h"
class AuthorRepsLb {
public:
    enum PathFeedback { PATH_GOOD, PATH_ECN, PATH_NACK, PATH_TIMEOUT };
    explicit AuthorRepsLb(int size) : buffer(size), _crt_path(0) {}
    uint16_t nextEntropy_freezing(uint32_t paths) {
        if (buffer.explore_counter > 0) {
            buffer.explore_counter--;
            return rand() % paths;
        }
        if (buffer.isFrozenMode()) {
            if (buffer.isEmpty()) return rand() % paths;
            else return buffer.remove_frozen();
        } else {
            if (buffer.isEmpty() || buffer.getNumberFreshEntropies() == 0)
                return _crt_path = rand() % paths;
            else return buffer.remove_earliest_fresh();
        }
    }
    void processEv_freezing(uint16_t path_id, PathFeedback feedback,
                            uint64_t now, uint32_t bdp_wire_packets) {
        if (buffer.isFrozenMode() && now > buffer.can_exit_frozen_mode) {
            buffer.setFrozenMode(false);
            buffer.resetBuffer();
            buffer.explore_counter = bdp_wire_packets;
        }
        if ((feedback == PATH_GOOD) && !buffer.isFrozenMode())
            buffer.add(path_id);
        else if (buffer.isFrozenMode() && feedback == PATH_GOOD)
            buffer.add(path_id);
    }
    CircularBufferREPS<int> buffer;
private:
    uint16_t _crt_path;
};
#endif
