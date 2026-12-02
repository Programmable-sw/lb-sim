#ifndef HTSIM_GLB_AUDIT_H
#define HTSIM_GLB_AUDIT_H
#include <algorithm>
#include <array>
#include <cstdlib>
#include <cstdint>
#include <cmath>
#include <limits>
#include <map>
#include <ostream>
#include <string>
#include <tuple>
#include <vector>

// Passive observations only: no queues, clocks, RNG, or simulator callbacks.
class GlbAudit {
    struct Histogram {
        std::array<uint64_t,10001> bins{};
        uint64_t n=0;double max=0;
        void add(double value) {
            const double v=std::max(0.,std::min(1.,value));
            ++bins[std::min<unsigned>(10000,unsigned(v*10000))];++n;max=std::max(max,v);
        }
        double quantile(double fraction) const {
            if(!n)return 0;
            uint64_t target=std::max<uint64_t>(1,uint64_t(std::ceil(n*fraction))),sum=0;
            for(unsigned i=0;i<bins.size();++i)if((sum+=bins[i])>=target)return i/10000.;
            return 1.;
        }
    };
    struct Stat {
        uint64_t n = 0, saturated = 0;
        double sum = 0, min = std::numeric_limits<double>::infinity(), max = 0;
        void add(double v) { ++n; sum += v; min = std::min(min,v); max = std::max(max,v); saturated += v >= 1; }
        void dump(std::ostream& o, const char* name) const {
            o << ' ' << name << "_sum=" << sum << ' ' << name << "_min=" << (n ? min : 0)
              << ' ' << name << "_max=" << max << ' ' << name << "_saturated=" << saturated;
        }
    };
    struct Path { uint64_t n=0, changes=0; std::array<Stat,5> factors; Stat score;
        std::array<uint64_t,16> transitions = {{0}};
        std::array<uint64_t,4> levels = {{0,0,0,0}}; };
    struct PreviousPath { bool valid=false; uint8_t level=0; };
    struct Selection { uint64_t n=0, vector_changes=0, tie=0, quality=0; std::map<uint32_t,uint64_t> chosen; };
    struct PreviousSelection { bool valid=false; std::vector<uint8_t> levels; std::vector<uint32_t> spines, members; };
    struct Feedback { uint64_t n=0, accepted=0; Stat generated_age, arrival_delay;
        std::array<uint64_t,8> hist = {{0,0,0,0,0,0,0,0}}; };
    typedef std::tuple<uint32_t,uint32_t,uint32_t,uint64_t> PathKey;
    typedef std::tuple<uint32_t,uint32_t,uint64_t> RouteKey;
    bool enabled_;
    std::array<Histogram,6> distributions_;
    Histogram same_level_spread_;
    std::array<uint64_t,5> distinct_levels_{};
    uint64_t all_same_=0,decision_count_=0;
    uint64_t queue_decisions_=0,queue_paths_=0,queue_hot_=0,queue_slots_=0,queue_hot_slots_=0;
    uint64_t queue_selected_hot_=0,queue_healthy_alternative_=0,queue_hot_with_healthy_=0,queue_unknown_=0;
    std::map<PathKey,Path> paths_;
    std::map<std::tuple<uint32_t,uint32_t,uint32_t>,PreviousPath> previous_paths_;
    std::map<RouteKey,Selection> selections_;
    std::map<std::pair<uint32_t,uint32_t>,PreviousSelection> previous_selections_;
    std::map<PathKey,Feedback> feedback_;
    std::map<PathKey,Feedback> lookup_age_;
    std::map<PathKey,std::array<Stat,3> > generated_;
public:
    static const uint64_t bin_ps = 100000000; // 100 us, activity driven; no timer.
    explicit GlbAudit(bool enabled): enabled_(enabled) {}
    static GlbAudit& instance() { static GlbAudit a([] { const char* e=std::getenv("HTSIM_FABRIC_AUDIT"); return e && std::string(e)=="1"; }()); return a; }
    bool enabled() const { return enabled_; }
    // ROCE data decisions only. Hot = observed local queue or fresh remote queue >= Kmax.
    // Unknown remote state is not silently classified as healthy/congested.
    void queueSelection(const std::vector<bool>& available,const std::vector<bool>& hot,
                        const std::vector<bool>& known,const std::vector<uint32_t>& candidates,
                        uint32_t selected) {
        if(!enabled_)return;
        ++queue_decisions_;bool healthy=false;
        for(unsigned i=0;i<available.size();++i)if(available[i]) {
            ++queue_paths_;queue_hot_+=known[i]&&hot[i];healthy|=known[i]&&!hot[i];
        }
        queue_slots_+=candidates.size();
        for(auto i:candidates)queue_hot_slots_+=known[i]&&hot[i];
        const bool chosen_hot=selected<known.size()&&known[selected]&&hot[selected];
        queue_selected_hot_+=chosen_hot;queue_healthy_alternative_+=healthy;
        queue_hot_with_healthy_+=chosen_hot&&healthy;
        queue_unknown_+=selected>=known.size()||!known[selected];
    }
    void generated(uint32_t spine,uint32_t dst,uint64_t sampled,uint64_t now) {
        if(!enabled_) return;
        auto& p=generated_[PathKey(spine,dst,spine,now/bin_ps)];
        p[0].add(sampled); p[1].add(now); p[2].add(now>=sampled?now-sampled:0);
    }
    void path(uint32_t src,uint32_t dst,uint32_t spine,uint64_t now,
              const std::array<double,5>& factors,double score,uint8_t level) {
        if (!enabled_) return;
        Path& p=paths_[PathKey(src,dst,spine,now/bin_ps)]; ++p.n;
        for (unsigned i=0;i<5;++i) p.factors[i].add(factors[i]);
        for (unsigned i=0;i<5;++i) distributions_[i].add(factors[i]);
        distributions_[5].add(score);
        p.score.add(score); if (level<4) ++p.levels[level];
        PreviousPath& prev=previous_paths_[std::make_tuple(src,dst,spine)];
        if (prev.valid && prev.level!=level) {
            ++p.changes;
            if(prev.level<4 && level<4) ++p.transitions[4*prev.level+level];
        }
        prev.valid=true; prev.level=level;
    }
    void selection(uint32_t src,uint32_t dst,uint64_t now,
                   const std::vector<uint8_t>& levels,const std::vector<uint32_t>& spines,
                   const std::vector<uint32_t>& candidates,uint32_t chosen,
                   const std::vector<double>& scores = {}) {
        if (!enabled_) return;
        std::array<bool,4> seen{};
        std::array<unsigned,4> per_level{};
        std::array<double,4> lo{{1,1,1,1}},hi{{0,0,0,0}};
        for(unsigned i=0;i<levels.size();++i)if(levels[i]<4) {
            const unsigned l=levels[i];seen[l]=true;
            if(i<scores.size()) {++per_level[l];lo[l]=std::min(lo[l],scores[i]);hi[l]=std::max(hi[l],scores[i]);}
        }
        unsigned distinct=0;for(bool b:seen)distinct+=b;
        ++distinct_levels_[distinct];++decision_count_;all_same_+=distinct==1;
        for(unsigned l=0;l<4;++l)if(per_level[l]>=2)same_level_spread_.add(hi[l]-lo[l]);
        std::vector<uint32_t> members;
        for (uint32_t i:candidates) if(i<spines.size()) members.push_back(spines[i]);
        std::sort(members.begin(),members.end());
        Selection& s=selections_[RouteKey(src,dst,now/bin_ps)]; ++s.n; ++s.chosen[chosen];
        PreviousSelection& p=previous_selections_[std::make_pair(src,dst)];
        const bool changed = p.levels!=levels || p.spines!=spines;
        if(p.valid) { s.vector_changes += changed; if(p.members!=members) { if(changed) ++s.quality; else ++s.tie; } }
        p.valid=true; p.levels=levels; p.spines=spines; p.members=members;
    }
    void feedback(uint32_t src,uint32_t dst,uint32_t spine,uint64_t now,
                  uint64_t generated,bool accepted, bool lookup=false) {
        if(!enabled_) return;
        Feedback& f=(lookup ? lookup_age_ : feedback_)[PathKey(src,dst,spine,now/bin_ps)]; ++f.n; f.accepted+=accepted;
        const uint64_t age=now>=generated?now-generated:0;
        f.generated_age.add(age);
        f.arrival_delay.add(age);
        const uint64_t bounds[]={1000000,5000000,10000000,15000000,30000000,100000000,1000000000};
        unsigned b=0; while(b<7 && age>=bounds[b]) ++b; ++f.hist[b];
    }
    void dump(std::ostream& o,uint64_t now) const {
        if(!enabled_) return;
        o << "GLB_AUDIT now_ps=" << now << " bin_width_ps=" << bin_ps
          << " factors=local_queue,local_util,remote_queue,remote_util,remote_busy age_hist_upper_ps=1000000,5000000,10000000,15000000,30000000,100000000,1000000000,inf\n";
        o<<"GLB_AUDIT_QUEUE_SELECTION data_decisions="<<queue_decisions_<<" available_paths="<<queue_paths_
         <<" known_hot_paths="<<queue_hot_<<" top4_slots="<<queue_slots_<<" hot_top4_slots="<<queue_hot_slots_
         <<" selected_hot="<<queue_selected_hot_<<" healthy_alternative_decisions="<<queue_healthy_alternative_
         <<" hot_with_healthy="<<queue_hot_with_healthy_<<" selected_unknown="<<queue_unknown_<<'\n';
        const char* names[]={"local_queue","local_util","remote_queue","remote_util","remote_busy"};
        o<<"GLB_AUDIT_DISTRIBUTION decisions="<<decision_count_<<" all_same="<<all_same_
         <<" histogram_width=0.0001 quantiles=lower_bin_edges distinct_levels=";
        for(auto n:distinct_levels_)o<<n<<',';
        o<<" same_level_groups="<<same_level_spread_.n<<" same_level_spread_p50="<<same_level_spread_.quantile(.5)
         <<" same_level_spread_p99="<<same_level_spread_.quantile(.99)<<" same_level_spread_max="<<same_level_spread_.max<<'\n';
        for(unsigned i=0;i<6;++i) {
            const Histogram& h=distributions_[i];
            o<<"GLB_AUDIT_QUANTILES metric="<<(i<5?names[i]:"score")<<" count="<<h.n
             <<" p10="<<h.quantile(.1)<<" p50="<<h.quantile(.5)<<" p90="<<h.quantile(.9)
             <<" p99="<<h.quantile(.99)<<" max="<<h.max<<'\n';
        }
        for(const auto& it:paths_) { const auto& k=it.first; const Path& p=it.second;
            o << "GLB_AUDIT_PATH src=" << std::get<0>(k) << " dst=" << std::get<1>(k) << " spine=" << std::get<2>(k) << " bin=" << std::get<3>(k) << " count=" << p.n << " level_changes=" << p.changes;
            for(unsigned i=0;i<5;++i) p.factors[i].dump(o,names[i]);
            p.score.dump(o,"score");
            o << " levels="; for(auto n:p.levels) o << n << ',';
            o << " transition_matrix_from_to="; for(auto n:p.transitions) o << n << ',';
            o << '\n'; }
        for(const auto& it:selections_) { const auto& k=it.first; const Selection& s=it.second;
            o << "GLB_AUDIT_SELECT src=" << std::get<0>(k) << " dst=" << std::get<1>(k) << " bin=" << std::get<2>(k) << " count=" << s.n << " level_vector_changes=" << s.vector_changes << " membership_tie_changes=" << s.tie << " membership_quality_changes=" << s.quality << " chosen_spines=";
            for(const auto& c:s.chosen) o << c.first << ':' << c.second << ',';
            o << '\n'; }
        for(const auto& it:generated_) {
            o << "GLB_AUDIT_GENERATED spine=" << std::get<0>(it.first) << " dst=" << std::get<1>(it.first) << " bin=" << std::get<3>(it.first) << " count=" << it.second[0].n;
            it.second[0].dump(o,"sampled_at_ps"); it.second[1].dump(o,"generated_at_ps"); it.second[2].dump(o,"sample_to_generation_ps"); o << '\n';
        }
        for (unsigned kind=0;kind<2;++kind) for(const auto& it:(kind ? lookup_age_ : feedback_)) { const auto& k=it.first; const Feedback& f=it.second;
            o << (kind ? "GLB_AUDIT_LOOKUP_AGE src=" : "GLB_AUDIT_FEEDBACK src=") << std::get<0>(k) << " dst=" << std::get<1>(k) << " spine=" << std::get<2>(k) << " bin=" << std::get<3>(k) << " count=" << f.n << " accepted=" << f.accepted;
            f.generated_age.dump(o,"generated_age_ps"); if(!kind) f.arrival_delay.dump(o,"arrival_delay_ps");
            o << " age_hist="; for(auto n:f.hist) o << n << ','; o << '\n'; }
    }
};
#endif
