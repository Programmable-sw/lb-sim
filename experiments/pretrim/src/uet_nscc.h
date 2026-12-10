#pragma once
// Copyright (c) 2026 Ultra Ethernet Consortium. BSD-2-Clause, see upstream/UET-LICENSE.txt.
// Sender-only NSCC, adapted from ultraethernet/uet-htsim 65ea315, htsim/sim/uec.cpp.
// The local transport supplies unique ACK bytes and attempt-qualified NACKs.
#include <algorithm>
#include <cstdint>
#include <set>
#include <utility>

namespace pretrim {
class UetNscc {
    using U = uint64_t;
    const U mtu, network_rtt, target;
    const double gbps, scale, alpha, fair, eta;
    U base, bdp, maximum, window;
    U average=0, achieved=0, received=0, ignored=0, ignore_budget=0;
    U deadline=0, last_dec=0, last_adjust=0, increase_bytes=0, fast_bytes=0;
    U nack_qa_count=0, ack_qa_count=0;
    bool triggered=false, fast=false;
    std::set<std::pair<U,U>> feedback;

    void observe_rtt(U raw) {
        if(raw && raw<base){base=raw;bdp=base*gbps/8000.;maximum=3*bdp/2;}
    }
    void bound() { window=std::max(mtu,std::min(window,maximum)); }
    bool quick_adapt(bool loss,bool skip,U delay,U now,U flight) {
        bool stop=skip && ignored<ignore_budget;
        if (!stop && now>deadline) {
            if (deadline && (loss || triggered || delay>4*target) && achieved<(maximum>>3)) {
                window=std::max(mtu,achieved);
                ignore_budget=flight;
                ignored=0;
                triggered=false;
                ++(loss?nack_qa_count:ack_qa_count);
                stop=true;
            }
            achieved=0;
            deadline=now+base+target;
        }
        if (stop) received=increase_bytes=0;
        return stop;
    }
public:
    UetNscc(U wire_mtu,U payload,U rtt,double rate,bool trimming,bool initial_one_bdp=false):
        mtu(wire_mtu),network_rtt(rtt),target(trimming?3*rtt/4:rtt),
        gbps(rate),scale((rtt*rate/8000.)/150000.),alpha(4.*payload*scale/12000000.),
        fair(5.*payload*scale),eta(.15*payload*scale),base(rtt),
        bdp(rtt*rate/8000.),maximum(3*bdp/2),window(initial_one_bdp?bdp:maximum) {}
    U window_bytes()const{return window;}
    U bdp_bytes()const{return bdp;}
    U max_window_bytes()const{return maximum;}
    U nack_qa()const{return nack_qa_count;}
    U ack_qa()const{return ack_qa_count;}
    void ack(U bytes,bool ce,U raw,U now,U flight) {
        achieved+=bytes; received+=bytes; ignored+=bytes;
        observe_rtt(raw);
        U delay=raw>=base?raw-base:average;
        if(raw>=base)average=.9875*average+.0125*(!ce && delay>target?.25*base:delay);
        if(quick_adapt(false,ce,delay,now,flight))return;
        if(!ce && delay>=target)increase_bytes+=fair*bytes;
        else if(!ce){
            if(delay<1000000){
                fast_bytes+=bytes;
                if(fast_bytes>window || fast){window+=bytes*.25*scale;fast=true;}
            }else{fast_bytes=0;fast=false;}
            if(!fast)increase_bytes+=alpha*bytes*(target-delay);
        }else if(delay>=target){
            fast=false;fast_bytes=0;
            if(average>target && now-last_dec>base){
                window*=std::max(1.-.8*(average-target)/average,.5);
                last_dec=now;
            }
        }
        bound();
        if(received>8*mtu || now-last_adjust>network_rtt){
            window+=increase_bytes/window;
            if(now-last_adjust>=network_rtt){window+=eta;last_adjust=now;}
            received=increase_bytes=0;
        }
        bound();
    }
    bool nack(U psn,U attempt,U bytes,bool /*pretrim*/,bool current,U now,U flight,U raw){
        if(!current || !feedback.emplace(psn,attempt).second)return false;
        observe_rtt(raw);
        ignored+=bytes;
        average=.9875*average+.0125*network_rtt;
        triggered=true;
        if(!quick_adapt(true,true,0,now,flight)){
            window=window>bytes?window-bytes:0;
            bound();
        }
        return true;
    }
    void acked(U psn){
        auto it=feedback.lower_bound({psn,0});
        while(it!=feedback.end() && it->first==psn)it=feedback.erase(it);
    }
    void loss_timeout(){window=window>mtu?std::max(mtu,window-mtu):mtu;}
};
}
