#ifndef CONGA_MODEL_H
#define CONGA_MODEL_H

#include <algorithm>
#include <iterator>
#include <stdint.h>
#include <vector>

struct CongaConfig {
    uint64_t flowlet_timeout_ps;
    uint64_t dre_period_ps;
    double alpha;
    uint64_t feedback_age_ps;
    uint32_t quantization_bits;
    bool dre_global_phase;
    bool uniform_sampling;

    static CongaConfig literature_defaults() {
        CongaConfig config;
        config.flowlet_timeout_ps = 100000000ULL;
        config.dre_period_ps = 50000000ULL;
        config.alpha = 0.2;
        config.feedback_age_ps = 500000000ULL;
        config.quantization_bits = 3;
        config.dre_global_phase = false;
        config.uniform_sampling = false;
        return config;
    }
};

inline uint64_t conga_decay_dre(uint64_t value, uint64_t periods) {
    while (periods-- && value)
        value = value * 4 / 5;
    return value;
}

inline uint8_t conga_quantize_dre(uint64_t bytes, uint64_t bitrate_bps,
                                  uint64_t period_ps, double alpha,
                                  uint32_t bits) {
    if (!bitrate_bps || !period_ps || alpha <= 0.0 || !bits)
        return 0;
    const long double capacity_bytes =
        (long double)bitrate_bps * (long double)period_ps /
        (8000000000000.0L * (long double)alpha);
    const uint32_t maximum = bits >= 8 ? 255u : ((1u << bits) - 1u);
    uint64_t metric = (uint64_t)((long double)bytes * (1u << bits) /
                                 capacity_bytes);
    return (uint8_t)std::min<uint64_t>(metric, maximum);
}

inline uint32_t conga_choose_uplink(const std::vector<uint32_t>& scores,
                                    uint32_t preferred,
                                    uint32_t random_value,
                                    bool& random_needed) {
    random_needed = false;
    if (scores.empty())
        return 0;
    const uint32_t minimum = *std::min_element(scores.begin(), scores.end());
    std::vector<uint32_t> candidates;
    for (uint32_t i = 0; i < scores.size(); ++i)
        if (scores[i] == minimum)
            candidates.push_back(i);
    if (preferred < scores.size() && scores[preferred] == minimum)
        return preferred;
    random_needed = candidates.size() > 1;
    return candidates[random_value % candidates.size()];
}

inline uint32_t conga_choose_uplink(const std::vector<uint32_t>& scores,
                                    uint32_t preferred,
                                    uint32_t random_value) {
    bool random_needed = false;
    return conga_choose_uplink(scores, preferred, random_value, random_needed);
}

template <typename Table, typename Time>
bool conga_select_feedback(Table& table, Time now, Time max_age,
                           uint32_t random_value, uint32_t& selected_path,
                           uint8_t& selected_metric) {
    for (typename Table::iterator it = table.begin(); it != table.end();) {
        if (now >= it->second.updated && now - it->second.updated > max_age)
            it = table.erase(it);
        else
            ++it;
    }
    if (table.empty())
        return false;

    typename Table::iterator selected = table.begin();
    std::advance(selected, random_value % table.size());
    selected_path = selected->first;
    selected_metric = selected->second.metric;
    return true;
}

// ns-3 GetBestPath examines a random contiguous window of at most four
// paths in its ordered routing table, rather than all available paths.
inline uint32_t conga_choose_sampled_uplink(
    const std::vector<uint32_t>& scores, uint32_t preferred,
    uint32_t sample_random, uint32_t tie_random) {
    if (scores.empty()) return 0;
    const uint32_t count = std::min<uint32_t>(4, scores.size());
    const uint32_t first = sample_random % (scores.size() - count + 1);
    std::vector<uint32_t> sampled(scores.begin() + first,
                                 scores.begin() + first + count);
    const uint32_t relative_preferred =
        preferred >= first && preferred < first + count ?
        preferred - first : UINT32_MAX;
    return first + conga_choose_uplink(sampled, relative_preferred, tie_random);
}

#endif
