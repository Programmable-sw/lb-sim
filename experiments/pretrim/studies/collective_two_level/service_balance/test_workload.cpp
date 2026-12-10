#include "balanced_workload.h"
#include <deque>
#include <functional>
#include <set>
#include <sstream>
#include <stdexcept>

struct ByteTransport {
    std::deque<std::function<void()>> events;
    std::set<std::pair<int, int>> pairs;
    std::array<uint64_t, 2> bytes{};
    uint64_t now_ps() const { return 0; }
    bool valid() const { return events.empty(); }
    void schedule_ns(double ns, std::function<void()> fn) {
        if (ns != 10) throw std::runtime_error("incorrect submission delay");
        events.push_back(std::move(fn));
    }
    void submit(uint64_t, int src, int dst, uint64_t size, std::function<void()> tx, std::function<void()> rx, int key) {
        if (src == dst || src % 2 != dst % 2 || key != pair_key(src, dst, 0)
                || size != (src % 2 ? 1048576U : 262144U) || !pairs.emplace(src, dst).second)
            throw std::runtime_error("wrong directed demand");
        bytes[src % 2] += size;
        events.push_back(std::move(rx));
        events.push_back(std::move(tx));
    }
    void run() {
        while (!events.empty()) { auto next = std::move(events.front()); events.pop_front(); next(); }
    }
};

int main() {
    ByteTransport transport;
    std::ostringstream events;
    if (service_balance::run(transport, events) != 0 || transport.pairs.size() != 1984
            || transport.bytes[0] != 248ULL << 20 || transport.bytes[1] != 992ULL << 20)
        throw std::runtime_error("incomplete service-balanced demand");
}
