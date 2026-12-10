// Captured by the existing 1-us Leaf polling event, before the read becomes visible.
map<string,bool> study_previous_capture;
void study_capture(const string& port, bool paused, uint64_t queue, const pretrim::BetaSnapshot& batch) {
    if (paused == study_previous_capture[port]) return;
    study_previous_capture[port] = paused;
    const auto owner = port.substr(0,port.find('-'));
    cout << fixed << setprecision(6) << "{\"event\":\"gate_capture\",\"time_us\":" << timeAsUs(ev.now())
         << ",\"port\":\"" << port << "\",\"paused\":" << (paused ? "true" : "false")
         << ",\"sample_q\":" << queue << ",\"pg\":" << batch.pg << ",\"xoff\":" << batch.xoff
         << ",\"sampled_free\":" << batch.sampled_free << ",\"capacity\":" << mmu_shared_capacity(owner)
         << ",\"pgs\":[";
    auto table = switch_pgs.find(owner);
    for (int i=0; i<nics_per_leaf+spine_count; ++i) {
        uint64_t bytes=0;
        if (table!=switch_pgs.end()) {
            auto pg=table->second.find(i);
            if (pg!=table->second.end()) bytes=pg->second.bytes;
        }
        cout << (i ? "," : "") << bytes;
    }
    cout << "]}\n";
}
