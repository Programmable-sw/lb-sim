const auto capacity = mmu_shared_capacity(owner);
const auto choice = collective_study::choose_level(capacity, sampled_q, c.pg, c.xoff, trim_ingress_margin_bytes);
unsigned divisor = 0;
if (state.paused) {
    if (collective_policy == "adaptive") divisor = choice.divisor;
    else if (collective_policy == "f16") divisor = 16;
    else if (collective_policy == "f32") divisor = 32;
    else throw runtime_error("unexpected trim arm on observed PAUSE");
}
state.pause_alpha_divisor = divisor;
cout << fixed << setprecision(6)
     << "{\"event\":\"pause_alpha_gate\",\"port\":\"" << port << "\",\"time_us\":" << timeAsUs(ev.now())
     << ",\"sample_us\":" << timeAsUs(sampled_at) << ",\"episode\":" << state.episode
     << ",\"paused\":" << (state.paused ? "true" : "false")
     << ",\"pg\":" << c.pg << ",\"xoff\":" << c.xoff << ",\"sampled_free\":" << c.sampled_free
     << ",\"sample_q\":" << sampled_q << ",\"capacity\":" << capacity << ",\"extra_B\":" << choice.extra_bytes
     << ",\"cost_B\":" << choice.margin_cost << ",\"spread\":" << (choice.spread ? "true" : "false")
     << ",\"room\":" << (choice.room ? "true" : "false") << ",\"num\":" << (divisor ? 1 : 0)
     << ",\"den\":" << (divisor ? divisor : 1) << ",\"divisor\":" << divisor
     << ",\"cumulative_trims\":" << snapshot_trims << "}\n";
