#include <cassert>
#include <cmath>
#include <unordered_map>
#include <vector>
#include "../conga_model.h"

struct TestCongaPathInfo {
    uint8_t metric;
    uint64_t updated;

    TestCongaPathInfo(uint8_t value, uint64_t when)
        : metric(value), updated(when) {}
};

int main() {
    const uint64_t ps_per_us = 1000000ULL;
    const CongaConfig defaults = CongaConfig::literature_defaults();
    assert(defaults.flowlet_timeout_ps == 100 * ps_per_us);
    assert(defaults.dre_period_ps == 50 * ps_per_us);
    assert(std::fabs(defaults.alpha - 0.2) < 1e-12);
    assert(defaults.feedback_age_ps == 500 * ps_per_us);
    assert(defaults.quantization_bits == 3);

    assert(conga_decay_dre(1000, 1) == 800);
    assert(conga_decay_dre(1000, 2) == 640);
    assert(conga_quantize_dre(0, 400000000000ULL,
                              defaults.dre_period_ps, defaults.alpha, 3) == 0);
    assert(conga_quantize_dre(12500000, 400000000000ULL,
                              defaults.dre_period_ps, defaults.alpha, 3) == 7);
    std::vector<uint32_t> tied(4, 0);
    bool random_needed = false;
    assert(conga_choose_uplink(tied, UINT32_MAX, 2, random_needed) == 2);
    assert(random_needed);
    random_needed = true;
    assert(conga_choose_uplink(tied, 3, 17, random_needed) == 3);
    assert(!random_needed);

    std::vector<uint32_t> sampled_scores(8, 7);
    sampled_scores[0] = 0;
    sampled_scores[6] = 1;
    assert(conga_choose_sampled_uplink(sampled_scores, UINT32_MAX, 4, 0) == 6);
    assert(conga_choose_sampled_uplink(tied, 3, 0, 0) == 3);
    std::vector<uint32_t> scores;
    scores.push_back(4); scores.push_back(1); scores.push_back(3);
    random_needed = false;
    assert(conga_choose_uplink(scores, 0, 99, random_needed) == 1);
    assert(!random_needed);

    const uint64_t now = 1000 * ps_per_us;
    std::unordered_map<uint32_t, TestCongaPathInfo> feedback;
    feedback.insert(std::make_pair(
        7, TestCongaPathInfo(3, now - 499 * ps_per_us)));
    feedback.insert(std::make_pair(
        9, TestCongaPathInfo(6, now - 501 * ps_per_us)));
    uint32_t selected_path = UINT32_MAX;
    uint8_t selected_metric = 0;
    assert(conga_select_feedback(feedback, now, 500 * ps_per_us, 13,
                                 selected_path, selected_metric));
    assert(feedback.size() == 1);
    assert(feedback.find(9) == feedback.end());
    assert(selected_path == 7);
    assert(selected_metric == 3);
    selected_path = UINT32_MAX;
    selected_metric = 0;
    assert(conga_select_feedback(feedback, now, 500 * ps_per_us, 29,
                                 selected_path, selected_metric));
    assert(feedback.size() == 1);
    assert(selected_path == 7);
    assert(selected_metric == 3);
    return 0;
}
