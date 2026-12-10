const auto capacity = mmu_shared_capacity(owner);
const auto choice = derived_alpha::select(capacity, sampled_q, c.pg, c.xoff, trim_ingress_margin_bytes);
state.derived_numerator = state.paused ? choice.numerator : 0;
state.derived_denominator = state.paused ? choice.denominator : 1;
const auto headroom = c.xoff > c.pg ? c.xoff - c.pg : 0;
const auto cert_numerator = choice.additional ? choice.queue_cap : 0;
cout << fixed << setprecision(6)
     << "{\"event\":\"pause_alpha_gate\",\"port\":\"" << port << "\",\"time_us\":" << timeAsUs(ev.now())
     << ",\"sample_us\":" << timeAsUs(sampled_at) << ",\"episode\":" << state.episode
     << ",\"paused\":" << (state.paused ? "true" : "false")
     << ",\"sample_q\":" << sampled_q << ",\"pg\":" << c.pg << ",\"xoff\":" << c.xoff
     << ",\"sampled_free\":" << c.sampled_free << ",\"capacity\":" << capacity
     << ",\"guard\":" << trim_ingress_margin_bytes << ",\"headroom\":" << headroom
     << ",\"additional\":" << choice.additional << ",\"queue_cap\":" << choice.queue_cap
     << ",\"cert_num\":" << cert_numerator << ",\"cert_den\":" << capacity
     << ",\"num\":" << state.derived_numerator << ",\"den\":" << state.derived_denominator
     << ",\"cumulative_trims\":" << snapshot_trims << "}\n";
