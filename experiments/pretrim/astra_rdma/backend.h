#pragma once
#include <cstdint>
#include <functional>
#include <memory>
#include <optional>
#include <string>
#include <cmath>
#include <stdexcept>
namespace astra_rdma {
struct BackendConfig {
    int seed=41;
    size_t max_messages=8192;
    uint64_t max_payload_bytes=4ULL*1024*1024*1024;
    uint64_t max_time_us=20000;
    // Existing diagnostic impairment, used only by recovery acceptance tests.
    std::string diagnostic_impairment="none";
    std::string lb="ops",cc="auto";
    std::string effective_cc() const {return cc=="auto"?(lb=="ecmp"?"dcqcn":"mprdma_cc"):cc;}
    std::optional<double> dcqcn_initial_gbps;
    bool nscc_one_bdp=false;
    int fault_nic=-1, observe_nic=-1;
    double consume_gbps=200;
    uint64_t fault_start_us=50, fault_duration_us=1000, observe_until_us=3000;
    std::string trim_policy="off",trim_execution="ideal";
    bool trim_gated_ecn=false;
    bool trim_nack_ecn_only=false;
    int64_t trace_message=-1;
    uint64_t trim_threshold_bytes=102400;
    std::optional<uint64_t> trim_margin_bytes;
    double trim_rho=0.125,trim_poll_us=2,trim_read_delay_us=1;
    bool uses_sampled_coefficient() const {
        return trim_policy=="beta-continuous" || trim_policy=="beta-discrete" || trim_policy=="pause-alpha" || trim_policy=="fixed-1over128";
    }
    uint64_t effective_trim_margin_bytes() const {
        return trim_margin_bytes.value_or((trim_policy=="ingress" || trim_policy=="ingress-xon" ||
                                           uses_sampled_coefficient() ? 192 : 256) * 1024);
    }
    void validate_trim() const {
        if(trim_policy!="off" && trim_policy!="tail" && trim_policy!="fixed" && trim_policy!="rho" &&
           trim_policy!="ingress" && trim_policy!="tx-margin" && trim_policy!="ingress-xon" &&
           !uses_sampled_coefficient())
            throw std::invalid_argument("invalid trim policy '" + trim_policy +
                                        "' (expected off, tail, fixed, rho, ingress, ingress-xon, tx-margin, beta-continuous, beta-discrete or pause-alpha/fixed-1over128)");
        if(uses_sampled_coefficient() && trim_execution!="polled")
            throw std::invalid_argument("sampled coefficient requires polled execution");
        if(trim_gated_ecn && trim_policy!="ingress")
            throw std::invalid_argument("trim-gated ECN requires ingress policy");
        if(trim_execution!="ideal"&&trim_execution!="polled")throw std::invalid_argument("invalid trim execution");
        if(!std::isfinite(trim_rho)||trim_rho<0.000001||trim_rho>=0.9999995||
           !std::isfinite(trim_poll_us)||trim_poll_us<0.000001||trim_poll_us>max_time_us||
           !std::isfinite(trim_read_delay_us)||trim_read_delay_us<0||trim_read_delay_us>max_time_us||
           (trim_read_delay_us>0&&trim_read_delay_us<0.000001))
            throw std::invalid_argument("invalid trim timing/rho");
    }
};
class Backend {
    struct Impl;
    std::unique_ptr<Impl> impl_;
public:
    explicit Backend(const BackendConfig&);
    ~Backend();
    uint64_t now_ps()const;
    void schedule_ns(double delta,std::function<void()>);
    void submit(uint64_t id,int src,int dst,uint64_t bytes,
                std::function<void()> sent,std::function<void()> received,int ops_key=-1);
    void run();
    bool valid()const;
};
}
