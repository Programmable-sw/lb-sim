#pragma once
#include "direct_schedule.h"
#include "pair_keys.h"
#include <array>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace collective_study {
namespace detail {
constexpr int groups = 2, ranks = 32, nics = groups * ranks, rounds = 5;
constexpr uint64_t shard_bytes = 1ULL << 20;
static_assert((1 << rounds) == ranks);

// Bit i denotes the original shard at local rank i in this communicator.
inline uint32_t block_mask(int rank, int round) {
    const int width = 1 << round;
    const int first = rank / width * width;
    return static_cast<uint32_t>(((uint64_t{1} << width) - 1) << first);
}

struct GatherRank {
    uint32_t owned = 0;
    int round = 0;
    bool sent = false;
    // Independent rank progress can deliver a future round before we post its send.
    std::array<uint32_t, rounds> incoming{};
};

struct Message {
    uint64_t id;
    int src, dst;
    uint64_t bytes;
    int round;
    uint32_t shards;
};

template<class Network>
class CollectiveRun {
    Network& network_;
    std::ostream& out_;
    bool gather_;
    std::vector<astra_rdma::DirectSchedule> direct_;
    std::array<GatherRank, nics> state_{};
    std::array<uint64_t, nics> acked_bytes_{}, received_bytes_{};
    uint64_t issued_ = 0, submitted_ = 0, acked_ = 0, received_ = 0, payload_ = 0;

    void log(const char* event, const Message& m) {
        out_ << std::fixed << std::setprecision(6) << "{\"event\":\"" << event << "\",\"time_us\":"
             << network_.now_ps() / 1e6 << ",\"message\":" << m.id << ",\"src_nic\":" << m.src
             << ",\"dst_nic\":" << m.dst << ",\"bytes\":" << m.bytes << ",\"group\":" << m.src % groups
             << ",\"round\":" << m.round;
        if (gather_) out_ << ",\"shard_mask\":" << m.shards;
        out_ << "}\n";
    }

    void post(int src, int dst, uint64_t bytes, int round, uint32_t shards) {
        const Message m{issued_++, src, dst, bytes, round, shards};
        // Match the Direct backend's 10 ns from application readiness to RDMA submission.
        network_.schedule_ns(10, [this, m] {
            ++submitted_;
            payload_ += m.bytes;
            log("astra_submit", m);
            network_.submit(m.id, m.src, m.dst, m.bytes,
                [this, m] {
                    ++acked_;
                    acked_bytes_[m.src] += m.bytes;
                    log("astra_send_complete", m);
                    if (gather_) {
                        auto& rank = state_[m.src];
                        if (rank.round != m.round || rank.sent) throw std::logic_error("unexpected allgather ACK");
                        rank.sent = true;
                        advance_gather(m.src);
                    } else {
                        direct_[m.src % groups].sent(m.src / groups);
                    }
                },
                [this, m] {
                    ++received_;
                    received_bytes_[m.dst] += m.bytes;
                    log("astra_host_complete", m);
                    if (gather_) receive_gather(m);
                }, pair_key(m.src, m.dst, 0));
        });
    }

    void post_gather(int nic) {
        const auto& rank = state_[nic];
        const int local = nic / groups, width = 1 << rank.round;
        if (rank.owned != block_mask(local, rank.round)) throw std::logic_error("allgather sent incomplete shard set");
        post(nic, groups * (local ^ width) + nic % groups, shard_bytes * width, rank.round, rank.owned);
    }

    void receive_gather(const Message& m) {
        auto& rank = state_[m.dst];
        const int width = 1 << m.round;
        const int peer = (m.dst / groups) ^ width;
        if (m.src != groups * peer + m.dst % groups || m.shards != block_mask(peer, m.round)
                || m.bytes != shard_bytes * width || rank.incoming[m.round])
            throw std::logic_error("unexpected or duplicate allgather DATA");
        rank.incoming[m.round] = m.shards;
        advance_gather(m.dst);
    }

    void advance_gather(int nic) {
        auto& rank = state_[nic];
        if (!rank.sent || !rank.incoming[rank.round]) return;
        uint32_t incoming = rank.incoming[rank.round];
        if (rank.owned & incoming) throw std::logic_error("allgather shard received twice");
        rank.owned |= incoming;
        ++rank.round;
        rank.sent = false;
        if (rank.owned != block_mask(nic / groups, rank.round)) throw std::logic_error("invalid merged allgather block");
        if (rank.round < rounds) {
            post_gather(nic);
        } else {
            out_ << std::fixed << std::setprecision(6) << "{\"event\":\"study_rank_complete\",\"time_us\":"
                 << network_.now_ps() / 1e6 << ",\"group\":" << nic % groups << ",\"nic\":" << nic
                 << ",\"rank\":" << nic / groups << ",\"shard_mask\":" << rank.owned << "}\n";
        }
    }

public:
    CollectiveRun(Network& network, std::ostream& out, bool gather)
        : network_(network), out_(out), gather_(gather) {}

    int run() {
        for (int group = 0; group < groups; ++group) {
            if (gather_) {
                for (int local = 0; local < ranks; ++local) {
                    int nic = groups * local + group;
                    state_[nic].owned = uint32_t{1} << local;
                    post_gather(nic);
                }
            } else {
                direct_.emplace_back(ranks, 8, true, [this, group](int src, int dst) {
                    post(groups * src + group, groups * dst + group, shard_bytes, -1, 0);
                });
                direct_.back().start();
            }
        }
        network_.run();
        const uint64_t rank_bytes = shard_bytes * (ranks - 1);
        const uint64_t expected = nics * (gather_ ? rounds : ranks - 1);
        bool valid = network_.valid() && issued_ == expected && submitted_ == expected && acked_ == expected
                  && received_ == expected && payload_ == nics * rank_bytes;
        for (int nic = 0; nic < nics; ++nic) {
            valid &= acked_bytes_[nic] == rank_bytes && received_bytes_[nic] == rank_bytes;
            if (gather_) valid &= state_[nic].round == rounds && state_[nic].owned == UINT32_MAX;
        }
        out_ << "{\"event\":\"direct_result\",\"valid\":" << (valid ? "true" : "false")
             << ",\"messages\":" << submitted_ << ",\"acked\":" << acked_ << ",\"received\":" << received_
             << ",\"payload_bytes\":" << payload_ << "}\n";
        return valid ? 0 : 1;
    }
};
}

template<class Network>
int run_workload(Network& network, const std::string& work, std::ostream& out = std::cout) {
    if (work != "a2a" && work != "allgather") throw std::invalid_argument("unknown collective: " + work);
    return detail::CollectiveRun<Network>(network, out, work == "allgather").run();
}
}
