#ifndef HTSIM_CONFLICT_TRANSPORT_AUDIT_H
#define HTSIM_CONFLICT_TRANSPORT_AUDIT_H
#include <stdint.h>
#include <cstdlib>
#include <array>
#include <algorithm>
#include <cerrno>
#include <sstream>
#include <string>
// Passive mask integrator: intervals are half open; repeated dumps are safe.
class ConflictTransportAudit {
public:
    static bool selected(const char* list, uint64_t id) {
        if (!list || !*list) return false;
        std::stringstream in(list); std::string token;
        while (std::getline(in,token,',')) {
            if (token.empty() || token.find_first_not_of("0123456789")!=std::string::npos) continue;
            char* end=nullptr; errno=0;
            uint64_t value=std::strtoull(token.c_str(),&end,10);
            if (!errno && end && !*end && value==id) return true;
        }
        return false;
    }
    void transition(uint64_t now, unsigned mask) { finish(now); _mask=mask; }
    void finish(uint64_t now) {
        if (now<_last) return;
        _full[_mask]+=now-_last;
        const uint64_t end=std::min(now,uint64_t(1000000000));
        if (_last<end) _early[_mask]+=end-_last;
        _last=now;
    }
    uint64_t duration(unsigned mask) const { return _full.at(mask); }
    uint64_t early(unsigned mask) const { return _early.at(mask); }
private:
    std::array<uint64_t,32> _full{}, _early{};
    uint64_t _last=0; unsigned _mask=0;
};
#endif
