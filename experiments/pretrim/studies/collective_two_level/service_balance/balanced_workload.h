#pragma once
#include "direct_schedule.h"
#include "pair_keys.h"
#include <array>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <vector>

namespace service_balance {
constexpr std::array<uint64_t, 2> bytes_per_peer{256ULL << 10, 1ULL << 20};

template<class Network>
int run(Network& network, std::ostream& out = std::cout) {
    uint64_t next = 0, submitted = 0, acked = 0, received = 0, payload = 0;
    std::array<uint64_t, 64> acked_bytes{}, received_bytes{};
    std::vector<astra_rdma::DirectSchedule> schedules;
    auto log = [&](const char* event, uint64_t id, int src, int dst, uint64_t bytes) {
        out << std::fixed << std::setprecision(6) << "{\"event\":\"" << event << "\",\"time_us\":"
            << network.now_ps() / 1e6 << ",\"message\":" << id << ",\"src_nic\":" << src
            << ",\"dst_nic\":" << dst << ",\"bytes\":" << bytes << ",\"group\":" << src % 2
            << ",\"round\":-1,\"ops_key\":" << pair_key(src, dst, 0) << "}\n";
    };
    for (int group = 0; group < 2; ++group) {
        schedules.emplace_back(32, 8, true, [&, group](int local_src, int local_dst) {
            const int src = 2 * local_src + group, dst = 2 * local_dst + group;
            const uint64_t id = next++, bytes = bytes_per_peer[group];
            network.schedule_ns(10, [&, group, local_src, src, dst, id, bytes] {
                ++submitted;
                payload += bytes;
                log("astra_submit", id, src, dst, bytes);
                network.submit(id, src, dst, bytes, [&, group, local_src, src, dst, id, bytes] {
                    ++acked;
                    acked_bytes[src] += bytes;
                    log("astra_send_complete", id, src, dst, bytes);
                    schedules[group].sent(local_src);
                }, [&, src, dst, id, bytes] {
                    ++received;
                    received_bytes[dst] += bytes;
                    log("astra_host_complete", id, src, dst, bytes);
                }, pair_key(src, dst, 0));
            });
        });
    }
    for (auto& s : schedules) s.start();
    network.run();
    bool valid = network.valid() && submitted == 1984 && next == submitted && acked == submitted && received == submitted
              && payload == 32 * 31 * (bytes_per_peer[0] + bytes_per_peer[1]);
    for (int nic = 0; nic < 64; ++nic)
        valid &= acked_bytes[nic] == 31 * bytes_per_peer[nic % 2] && received_bytes[nic] == acked_bytes[nic];
    out << "{\"event\":\"direct_result\",\"valid\":" << (valid ? "true" : "false")
        << ",\"messages\":" << submitted << ",\"acked\":" << acked << ",\"received\":" << received
        << ",\"payload_bytes\":" << payload << "}\n";
    return valid ? 0 : 1;
}
}
