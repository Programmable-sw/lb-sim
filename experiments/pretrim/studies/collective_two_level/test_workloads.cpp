#include "workloads.h"
#include "pair_keys.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <functional>
#include <iostream>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace {
constexpr uint64_t mib = 1ULL << 20;
constexpr uint64_t submit_delay_ps = 10000;

void require(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}

struct Transfer {
    int src, dst;
    uint64_t bytes, submit, ack, host;
};

// A timed byte transport lets each callback be delayed independently of its mate.
class TimedBackend {
    using Callback = std::function<void()>;
    std::map<std::pair<uint64_t, uint64_t>, Callback> events_;
    uint64_t now_ = 0, serial_ = 0;

public:
    std::map<uint64_t, Transfer> flows;
    uint64_t now_ps() const { return now_; }
    bool valid() const { return events_.empty(); }
    void schedule_ns(double delay, Callback fn) {
        events_.emplace(std::make_pair(now_ + uint64_t(delay * 1000), serial_++), std::move(fn));
    }
    void submit(uint64_t id, int src, int dst, uint64_t bytes, Callback ack, Callback host, int key) {
        require(src != dst && src % 2 == dst % 2, "unexpected collective peer");
        require(key == pair_key(src, dst, 0), "unstable OPS stream");
        require(flows.emplace(id, Transfer{src, dst, bytes, now_, 0, 0}).second, "reused message ID");
        double ack_delay = src / 2 % 2 ? 60 : 4;
        // Hold one rank's first send ACK. Peers can deliver future-round data to it meanwhile.
        if (src == 0 && dst == 2 && bytes == mib) ack_delay = 2000;
        schedule_ns(ack_delay, [this, id, ack] { flows.at(id).ack = now_; ack(); });
        schedule_ns(src / 2 % 2 ? 13 : 30, [this, id, host] { flows.at(id).host = now_; host(); });
    }
    void run() {
        while (!events_.empty()) {
            auto event = events_.extract(events_.begin());
            now_ = event.key().first;
            event.mapped()();
        }
    }
};

uint64_t field(const std::string& line, const std::string& name) {
    std::string key = "\"" + name + "\":";
    auto at = line.find(key);
    require(at != std::string::npos, "missing trace field");
    return std::stoull(line.substr(at + key.size()));
}

void check_workload(const std::string& work) {
    TimedBackend network;
    std::ostringstream log;
    require(collective_study::run_workload(network, work, log) == 0, "workload failed");
    bool gather = work == "allgather";
    require(network.flows.size() == (gather ? 320 : 1984), "incorrect total message count");
    std::array<std::vector<Transfer>, 64> outgoing;
    std::map<std::pair<int, int>, Transfer> pairs;
    std::array<uint64_t, 64> incoming_bytes{};
    for (const auto& [id, f] : network.flows) {
        require(f.ack > f.submit && f.host > f.submit, "incomplete message");
        require(pairs.emplace(std::make_pair(f.src, f.dst), f).second, "duplicate directed peer");
        outgoing.at(f.src).push_back(f);
        incoming_bytes.at(f.dst) += f.bytes;
    }

    bool waits_for_ack = false, waits_for_host = false, early_incoming = false;
    for (int nic = 0; nic < 64; ++nic) {
        const auto& sends = outgoing[nic];
        require(sends.size() == (gather ? 5 : 31), "incorrect sends per rank");
        uint64_t sent = 0;
        std::vector<uint64_t> ack_times;
        for (const auto& f : sends) { sent += f.bytes; ack_times.push_back(f.ack); }
        require(sent == 31 * mib && incoming_bytes[nic] == sent, "incorrect rank payload");
        std::sort(ack_times.begin(), ack_times.end());
        for (size_t i = 0; i < sends.size(); ++i) {
            const auto& f = sends[i];
            if (!gather) {
                require(f.bytes == mib && f.dst == 2 * ((nic / 2 + int(i) + 1) % 32) + nic % 2,
                        "wrong cyclic all-to-all pair or size");
                require(f.submit == (i < 8 ? 0 : ack_times[i - 8]) + submit_delay_ps,
                        "Strict8 did not refill on the next outgoing ACK");
                continue;
            }
            require(f.dst == (nic ^ (2 << i)) && f.bytes == (mib << i), "wrong XOR partner or round size");
            if (i == 0) {
                require(f.submit == submit_delay_ps, "ranks started at different times");
                continue;
            }
            const auto& previous = sends[i-1];
            uint64_t received = pairs.at({previous.dst, nic}).host;
            require(f.submit == std::max(previous.ack, received) + submit_delay_ps,
                    "round launched without both local prerequisites or used a global barrier");
            waits_for_ack |= previous.ack > received;
            waits_for_host |= previous.ack < received;
            early_incoming |= pairs.at({f.dst, nic}).host < f.submit;
        }
    }
    if (gather) require(waits_for_ack && waits_for_host && early_incoming, "missing callback ordering coverage");

    std::istringstream lines(log.str());
    std::string line;
    size_t messages = 0, complete = 0, results = 0;
    while (std::getline(lines, line)) {
        if (line.find("\"event\":\"astra_") != std::string::npos) {
            ++messages;
            if (!gather) continue;
            int src = int(field(line, "src_nic")), round = int(field(line, "round"));
            require(round >= 0 && round < 5 && field(line, "group") == uint64_t(src % 2), "wrong gather tag");
            uint32_t mask = 0;
            for (int r = 0; r < 32; ++r) if ((r >> round) == (src / 2 >> round)) mask |= uint32_t{1} << r;
            require(field(line, "shard_mask") == mask, "wrong transmitted shard set");
        } else if (line.find("\"event\":\"study_rank_complete\"") != std::string::npos) {
            ++complete;
            require(field(line, "shard_mask") == UINT32_MAX, "rank finished without all original shards");
        } else if (line.find("\"event\":\"direct_result\"") != std::string::npos) {
            ++results;
            require(line.find("\"valid\":true") != std::string::npos && field(line, "messages") == network.flows.size()
                    && field(line, "acked") == network.flows.size() && field(line, "received") == network.flows.size()
                    && field(line, "payload_bytes") == 64 * 31 * mib, "invalid collective result");
        }
    }
    require(messages == 3 * network.flows.size() && complete == (gather ? 64 : 0) && results == 1,
            "incomplete event stream");
}
}

int main() {
    try {
        check_workload("a2a");
        check_workload("allgather");
        std::cout << "Strict8 and recursive doubling passed peer, payload, provenance and callback checks\n";
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
