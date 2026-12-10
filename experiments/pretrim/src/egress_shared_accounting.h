#pragma once
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <map>
#include <string>

namespace pretrim {
// One ingress PG's resident bytes, with a second index by switch egress.
// These are labels on the existing MMU bytes, not another buffer allocation.
class EgressPoolLabels {
    using Pools = std::array<uint64_t, 3>; // reserve, shared, headroom
    std::map<std::string, Pools> resident;
public:
    uint64_t shared(const std::string& port) const {
        auto it = resident.find(port);
        return it == resident.end() ? 0 : it->second[1];
    }

    void enqueue(const std::string& port, uint32_t reserve, uint32_t shared, uint32_t headroom) {
        auto& local = resident[port];
        local[0] += reserve;
        local[1] += shared;
        local[2] += headroom;
    }

    void release(const std::string& port, uint32_t reserve, uint32_t shared, uint32_t headroom) {
        auto it = resident.find(port);
        assert(it != resident.end());
        auto& local = it->second;
        Pools remaining{reserve, shared, headroom};
        for (size_t i = 0; i < local.size(); ++i) {
            auto bytes = std::min(local[i], remaining[i]);
            local[i] -= bytes;
            remaining[i] -= bytes;
        }
        // A departure from this egress may release a different pool than it
        // originally occupied. Relabel surviving bytes within the SAME PG so
        // each egress retains its byte count and the PG releases the exact
        // headroom/shared/reserve amounts chosen by the MMU.
        for (size_t needed = 0; needed < remaining.size(); ++needed) {
            if (!remaining[needed]) continue;
            for (auto& peer : resident) {
                auto& other = peer.second;
                for (size_t spare = 0; spare < local.size(); ++spare) {
                    const auto bytes = std::min({remaining[needed], other[needed], local[spare]});
                    other[needed] -= bytes;
                    other[spare] += bytes;
                    local[spare] -= bytes;
                    remaining[needed] -= bytes;
                }
                if (!remaining[needed]) break;
            }
            assert(remaining[needed] == 0);
        }
        if (local == Pools{}) resident.erase(it);
    }
};

inline bool exceeds_tail_threshold(uint64_t egress_shared, uint64_t shared_free, uint64_t shared_request) {
    // alpha_egress = 1, both operands projected after admitting this payload.
    if (shared_request > shared_free) return true;
    const uint64_t threshold = shared_free - shared_request;
    return egress_shared > threshold || shared_request > threshold - egress_shared;
}
}
