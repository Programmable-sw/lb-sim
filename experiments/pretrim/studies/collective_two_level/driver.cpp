#include "backend.h"
#include "workloads.h"
#include <iomanip>
#include <iostream>
#include <set>

std::string collective_policy;

int main(int argc, char** argv) {
    try {
        if (argc != 5) throw std::invalid_argument("usage: simulate a2a|allgather off|f32|f16|adaptive seed healthy|pulse100|full100");
        const std::string work=argv[1], profile=argv[4];
        collective_policy=argv[2];
        if (!std::set<std::string>{"off","f32","f16","adaptive"}.count(collective_policy))
            throw std::invalid_argument("unknown policy");
        if (!std::set<std::string>{"healthy","pulse100","full100"}.count(profile))
            throw std::invalid_argument("unknown NIC profile");
        if (work!="a2a" && work!="allgather") throw std::invalid_argument("unknown collective");
        astra_rdma::BackendConfig c;
        c.seed=std::stoi(argv[3]);
        c.lb="ops";
        c.observe_nic=56;
        c.observe_until_us=5000;
        c.fault_nic=profile=="healthy" ? -1 : 56;
        c.consume_gbps=profile=="healthy" ? 400 : 100;
        c.fault_start_us=50;
        c.fault_duration_us=profile=="pulse100" ? 200 : c.max_time_us-c.fault_start_us-1;
        c.trim_policy=collective_policy=="off" ? "off" : "pause-alpha";
        c.trim_execution="polled";
        c.trim_poll_us=c.trim_read_delay_us=1;
        c.trim_margin_bytes=192U*1024;
        std::cout << std::fixed << std::setprecision(6)
                  << "{\"event\":\"study_config\",\"work\":\"" << work << "\",\"profile\":\"" << profile
                  << "\",\"policy\":\"" << collective_policy << "\",\"seed\":" << c.seed
                  << ",\"fault_nic\":" << c.fault_nic << ",\"consume_gbps\":" << c.consume_gbps
                  << ",\"fault_start_us\":" << c.fault_start_us << ",\"fault_duration_us\":" << c.fault_duration_us
                  << ",\"poll_us\":1,\"read_us\":1,\"guard_bytes\":196608,\"nics\":64,\"leaves\":8,\"spines\":8}\n";
        astra_rdma::Backend network(c);
        return collective_study::run_workload(network,work);
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 2;
    }
}
