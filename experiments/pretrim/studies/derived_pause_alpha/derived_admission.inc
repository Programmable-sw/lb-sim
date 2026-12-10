const bool armed = pretrim && observed_gate;
const auto& state = trim_observed.at(port);
const auto free = mmu_shared_capacity(owner) - mmu_shared_used(owner);
cout << fixed << setprecision(6) << "{\"event\":\"curve_admit\",\"time_us\":" << timeAsUs(ev.now())
     << ",\"port\":\"" << port << "\",\"dst\":" << p->dst << ",\"message\":" << flows[p->flow].name.substr(6)
     << ",\"attempt\":" << p->attempt << ",\"retransmit\":" << (p->retransmit ? "true" : "false")
     << ",\"payload\":" << p->payload << ",\"q\":" << q << ",\"size\":" << p->memory
     << ",\"free\":" << free << ",\"num\":" << state.derived_numerator << ",\"den\":" << state.derived_denominator
     << ",\"gate\":" << armed << ",\"k\":" << (armed ? active_threshold : 0)
     << ",\"ingress\":" << destination_ingress(p) << ",\"psn\":" << p->psn
     << ",\"actual_pause\":" << actual_gate << ",\"trim\":" << generic_trim << "}\n";
