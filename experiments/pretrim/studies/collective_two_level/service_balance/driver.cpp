#include "backend.h"
#include "balanced_workload.h"
#include <set>

std::string collective_policy;

int main(int argc, char** argv) {
    try {
        if (argc != 5 || std::string(argv[1]) != "a2a-service-balance" || std::string(argv[4]) != "full100")
            throw std::invalid_argument("expected a2a-service-balance policy seed full100");
        collective_policy = argv[2];
        if (!std::set<std::string>{"off", "f32", "f16", "adaptive"}.count(collective_policy))
            throw std::invalid_argument("unknown policy");
        astra_rdma::BackendConfig c;
        c.seed = std::stoi(argv[3]);
        if (c.seed != 137 && c.seed != 211) throw std::invalid_argument("invalid study seed");
        c.lb = "ops";
        c.observe_nic = c.fault_nic = 56;
        c.observe_until_us = 5000;
        c.consume_gbps = 100;
        c.fault_duration_us = c.max_time_us - c.fault_start_us - 1;
        c.trim_policy = collective_policy == "off" ? "off" : "pause-alpha";
        c.trim_execution = "polled";
        c.trim_poll_us = c.trim_read_delay_us = 1;
        c.trim_margin_bytes = 192U * 1024;
        std::cout << "{\"event\":\"study_config\",\"work\":\"a2a-service-balance\",\"profile\":\"full100\",\"policy\":\""
                  << collective_policy << "\",\"seed\":" << c.seed << ",\"fault_nic\":56,\"consume_gbps\":100,"
                  << "\"fault_start_us\":50,\"fault_duration_us\":" << c.fault_duration_us
                  << ",\"poll_us\":1,\"read_us\":1,\"guard_bytes\":196608,\"nics\":64,\"leaves\":8,\"spines\":8,"
                  << "\"even_peer_bytes\":" << service_balance::bytes_per_peer[0]
                  << ",\"odd_peer_bytes\":" << service_balance::bytes_per_peer[1] << "}\n";
        astra_rdma::Backend network(c);
        return service_balance::run(network);
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 2;
    }
}
