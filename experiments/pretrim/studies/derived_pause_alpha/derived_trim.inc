cout << fixed << setprecision(6) << "{\"event\":\"derived_trim_applied\",\"time_us\":" << timeAsUs(ev.now())
     << ",\"port\":\"" << port << "\",\"message\":" << flows[p->flow].name.substr(6)
     << ",\"psn\":" << p->psn << ",\"attempt\":" << p->attempt << ",\"before\":" << original
     << ",\"after\":" << p->memory << ",\"header\":" << p->header
     << ",\"reason\":\"" << p->feedback_reason << "\"}\n";
