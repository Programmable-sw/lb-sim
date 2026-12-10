if (p->dst == 56 || observed_gate || actual_gate || p->retransmit) {
    const bool armed = pretrim && observed_gate;
    const unsigned divisor = armed ? trim_observed.at(port).pause_alpha_divisor : 0;
    const auto free = mmu_shared_capacity(owner) - mmu_shared_used(owner);
    cout << fixed << setprecision(6) << "{\"event\":\"curve_admit\",\"time_us\":" << timeAsUs(ev.now())
         << ",\"port\":\"" << port << "\",\"dst\":" << p->dst << ",\"message\":" << flows[p->flow].name.substr(6)
         << ",\"attempt\":" << p->attempt << ",\"retransmit\":" << (p->retransmit ? "true" : "false")
         << ",\"payload\":" << p->payload << ",\"q\":" << q << ",\"size\":" << p->memory
         << ",\"free\":" << free << ",\"num\":" << (divisor ? 1 : 0) << ",\"den\":" << (divisor ? divisor : 1)
         << ",\"d\":" << divisor << ",\"gate\":" << armed << ",\"k\":" << (armed ? active_threshold : 0)
         << ",\"ingress\":" << destination_ingress(p) << ",\"psn\":" << p->psn << ",\"actual_pause\":" << actual_gate
         << ",\"trim\":" << generic_trim << "}\n";
}
