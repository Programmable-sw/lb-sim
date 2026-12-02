/*
 * NSCC formulas adapted from ultraethernet/uet-htsim.
 * Copyright (c) 2026 Ultra Ethernet Consortium
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 * 2. Redistributions in binary form must reproduce the above copyright notice,
 *    this list of conditions and the following disclaimer in the documentation
 *    and/or other materials provided with the distribution.
 * THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
 * AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 * IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
 * ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
 * LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
 * CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 * SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 * INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 * CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 * ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 * POSSIBILITY OF SUCH DAMAGE.
 */
#ifndef HTSIM_MRC_NSCC_H
#define HTSIM_MRC_NSCC_H
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdint.h>
#include <stdexcept>

// MRC-only NSCC adapter. Formula reference: ultraethernet/uet-htsim
// 65ea315b25725df9791a5b93b61cbd6938cba0a8, htsim/sim/uec.cpp,
// initNsccParams, initNscc, updateCwndOnAck_NSCC, quick_adapt.
// Time is picoseconds, bandwidth bits/second, windows payload bytes.
// Receiver deduplication and timestamp validation belong to the caller.
// This ports NSCC, not UEC reliability, OnNewData, or DFC extensions.
class MrcNscc {
public:
    struct Counters { uint64_t fair=0, proportional=0, fast=0, multiplicative=0, quick=0, adjustments=0; };
    struct Epoch {
        uint64_t achievedBytes=0, ignoreBytes=0, ignoredBytes=0;
        uint64_t endTime=0;
    };
    struct Configuration {
        uint64_t networkRtt, linkSpeed, target;
        uint32_t wireMtu;
        uint8_t qaGate;
        double alpha, fair, eta, fastScale, gamma, smoothing, initialCwnd;
        bool referenceBound;
    };
    Configuration configuration() const {
        return {_networkRtt,_linkSpeed,_target,_wireMtu,_qaGate,
                _alpha,_fair,_eta,_fastScale,.8,.0125,_initialCwnd,_bound};
    }
    void configure(uint64_t networkRttPs, uint64_t linkSpeedBps,
                   uint64_t targetDelayPs, uint32_t mss,
                   double initialCwndBytes, uint64_t nowPs,
                   uint32_t wireMtu=0, uint8_t qaGate=3,
                   bool useReferenceBdpBound=true) {
        if (!networkRttPs || !linkSpeedBps || !targetDelayPs || !mss ||
            !std::isfinite(initialCwndBytes) || initialCwndBytes < 0 || qaGate > 63)
            throw std::invalid_argument("invalid MRC NSCC configuration");
        *this = MrcNscc();
        _networkRtt = _baseRtt = networkRttPs;
        _linkSpeed = linkSpeedBps;
        _target = targetDelayPs;
        _wireMtu = wireMtu ? wireMtu : mss;
        _bound = useReferenceBdpBound;
        _qaGate = qaGate;
        _networkBdp = networkRttPs * (double(linkSpeedBps) / 8e12);
        _scaleA = _networkBdp / referenceBdpBytes();
        _scaleB = double(targetDelayPs) / 12000000;
        _alpha = 4.0 * mss * _scaleA * _scaleB / targetDelayPs;
        _fair = 5.0 * mss * _scaleA;
        _eta = .15 * mss * _scaleA;
        _fastScale = .25 * _scaleA;
        _referenceMax = 1.5 * _networkBdp;
        _cwnd = initialCwndBytes ? initialCwndBytes : _referenceMax;
        _lastAdjust = _lastDecrease = nowPs;
        _epoch.endTime = deadline(nowPs, epochPeriod());
        _qaEpochStart=nowPs;
        setBounds();
        _initialCwnd = _cwnd;
    }

    void onAck(uint64_t now, bool ecn, uint64_t uniqueBytes,
               uint64_t measuredRtt, uint64_t inflightAfterAck) {
        _inflight = inflightAfterAck;
        // A valid duplicate's ECN/delay is still congestion feedback. It must
        // not generate ACK growth, eta, or goodput. No RTT means no new signal.
        if (!uniqueBytes && !measuredRtt) return;
        if (measuredRtt && measuredRtt < _baseRtt) {
            _baseRtt = measuredRtt;
            _referenceMax = 1.5 * _baseRtt * (double(_linkSpeed) / 8e12);
        }
        const uint64_t delay = measuredRtt > _baseRtt ? measuredRtt - _baseRtt : 0;
        updateDelay(delay, ecn);
        _receivedTotal = add(_receivedTotal, uniqueBytes);
        _epoch.ignoredBytes = add(_epoch.ignoredBytes, uniqueBytes);
        const bool ignore = quickAdapt(now, false, ecn, delay);
        // Credit belongs to the epoch in which ACK arrives, after rollover.
        _epoch.achievedBytes = add(_epoch.achievedBytes, uniqueBytes);
        _received = add(_received, uniqueBytes);
        if (ignore) {
            _inc = 0;
            _received = 0;
            setBounds();
            return;
        }
        if (!ecn && uniqueBytes && delay >= _target) {
            _inc += _fair * uniqueBytes;
            ++_counts.fair;
        } else if (!ecn && uniqueBytes) {
            if (fastIncrease(uniqueBytes, delay)) {
                ++_counts.fast;
            } else {
                _inc += _alpha * uniqueBytes * (_target - delay);
                ++_counts.proportional;
            }
        } else if (ecn && delay >= _target) {
            _increasing = false;
            _fastBytes = 0;
            if (_avgDelay > _target && now - _lastDecrease > _baseRtt) {
                _cwnd *= std::max(1.0 - .8 * (_avgDelay - _target) / _avgDelay, .5);
                _lastDecrease = now;
                ++_counts.multiplicative;
            }
        }
        setBounds();
        if (uniqueBytes && (_received > uint64_t(8) * _wireMtu ||
                            now - _lastAdjust >= _networkRtt)) {
            _cwnd += _inc / _cwnd;
            if (now - _lastAdjust >= _networkRtt) {
                _cwnd += _eta;
                _lastAdjust = now;
            }
            _inc = 0;
            _received = 0;
            ++_counts.adjustments;
        }
        setBounds();
    }

    // Invoke once per newly recognized failed transmission. Duplicate NACKs
    // and PSN-out-of-range feedback are reliability events, not new losses.
    // Positive cumulative/SACK evidence in feedback without a clean ACK's
    // ECN/delay signal. Count goodput and drain old ignore credit, but do not
    // manufacture fair/proportional/fast growth or fulfill periodic eta.
    // A previously triggered QA may still decrease the window at rollover.
    void onReceipt(uint64_t now, uint64_t uniqueBytes, uint64_t inflightAfterReceipt) {
        _inflight = inflightAfterReceipt;
        if (!uniqueBytes) return;
        _receivedTotal = add(_receivedTotal, uniqueBytes);
        _epoch.ignoredBytes = add(_epoch.ignoredBytes, uniqueBytes);
        const bool ignore = quickAdapt(now, false, true, 0);
        _epoch.achievedBytes = add(_epoch.achievedBytes, uniqueBytes);
        if (!ignore) _received = add(_received, uniqueBytes);
        setBounds();
    }
    // When the same NACK confirms other data, pass its unique receipt bytes
    // here, rather than calling onReceipt separately. This avoids charging
    // that feedback against an ignore budget it just created.
    void onLoss(uint64_t now, uint64_t failedBytes, uint64_t inflightAfterLoss,
                uint64_t uniqueReceivedBytes = 0) {
        _inflight = inflightAfterLoss;
        if (!failedBytes) {
            onReceipt(now, uniqueReceivedBytes, inflightAfterLoss);
            return;
        }
        _epoch.ignoredBytes = add(_epoch.ignoredBytes, failedBytes);
        _epoch.ignoredBytes = add(_epoch.ignoredBytes, uniqueReceivedBytes);
        _receivedTotal = add(_receivedTotal, uniqueReceivedBytes);
        updateDelay(_networkRtt, true);
        _triggerQuick = true;
        const bool ignore = quickAdapt(now, true, true, 0);
        _epoch.achievedBytes = add(_epoch.achievedBytes, uniqueReceivedBytes);
        if (!ignore) {
            _received = add(_received, uniqueReceivedBytes);
            _cwnd -= failedBytes;
        }
        setBounds();
    }
    void onSend(uint64_t, uint64_t bytes) { _inflight = add(_inflight, bytes); }
    double networkBdpBytes() const { return _networkBdp; }
    double referenceBdpBytes() const { return 150000; }
    double scalingFactorA() const { return _scaleA; }
    double scalingFactorB() const { return _scaleB; }
    double maxCwndBytes() const {
        return _bound ? std::max(_referenceMax, double(_wireMtu)) :
                        std::numeric_limits<double>::infinity();
    }
    double cwndBytes() const { return _cwnd; }
    double accumulatedIncrease() const { return _inc; }
    double averageDelay() const { return _avgDelay; }
    uint64_t baseRtt() const { return _baseRtt; }
    uint64_t inflightBytes() const { return _inflight; }
    uint64_t receivedBytes() const { return _receivedTotal; }
    Counters counters() const { return _counts; }
    Epoch epoch() const { return _epoch; }
    // Explicit diagnostic only: preserve all QA control-flow/state effects.
    void diagnosticQaNoCut(bool enabled, uint64_t exactTime=0) {
        _qaNoCut=enabled; _qaNoCutTime=exactTime;
    }
    struct QaObservation {
        uint64_t time=0,start=0,end=0,rawAchieved=0,achieved=0,inflight=0;
        uint64_t ignoreBytes=0,ignoredBytes=0,delay=0;
        double gate=0,before=0,candidate=0,after=0;
        bool trigger=false,loss=false,skip=false,delayHigh=false,staleEpoch=false;
        bool wouldShrink=false,actualShrink=false,intervened=false;
    };
    QaObservation lastQa() const { return _lastQa; }
    bool diagnosticFastActive() const {return _increasing;}
    uint64_t diagnosticFastBytes() const {return _fastBytes;}
    bool diagnosticIgnorePending() const {return _epoch.ignoredBytes<_epoch.ignoreBytes;}
private:
    static uint64_t add(uint64_t a, uint64_t b) {
        return b > UINT64_MAX - a ? UINT64_MAX : a + b;
    }
    static uint64_t deadline(uint64_t now, uint64_t duration) { return add(now, duration); }
    uint64_t epochPeriod() const { return add(_baseRtt, _target); }
    void setBounds() { _cwnd = std::min(std::max(_cwnd, double(_wireMtu)), maxCwndBytes()); }
    void updateDelay(uint64_t delay, bool ecn) {
        const double sample = !ecn && delay > _target ? _baseRtt * .25 : double(delay);
        _avgDelay = .0125 * sample + .9875 * _avgDelay;
    }
    bool fastIncrease(uint64_t bytes, uint64_t delay) {
        if (delay < 1000000) {
            _fastBytes = add(_fastBytes, bytes);
            if (_fastBytes > _cwnd || _increasing) {
                _cwnd += bytes * _fastScale;
                _increasing = true;
                return true;
            }
        } else {
            _fastBytes = 0;
        }
        _increasing = false;
        return false;
    }
    bool quickAdapt(uint64_t now, bool loss, bool skip, uint64_t delay) {
        if (_epoch.ignoredBytes < _epoch.ignoreBytes && skip) {
            if (now > _epoch.endTime) {
                _epoch.achievedBytes = 0;
                _epoch.endTime = deadline(now, epochPeriod());
                _qaEpochStart=now;
            }
            _inc = 0;
            _received = 0;
            return true;
        }
        if (now <= _epoch.endTime) return false;
        // An epoch missed across an idle interval is not lifetime goodput.
        const uint64_t achieved = now > deadline(_epoch.endTime, epochPeriod()) ?
                                  0 : _epoch.achievedBytes;
        bool adapted = false;
        if ((_triggerQuick || loss || double(delay) > 4.0 * _target) &&
            double(achieved) < std::ldexp(_referenceMax, -int(_qaGate))) {
            // Reference sets achieved directly; this adapter also prevents QA
            // increasing an already smaller window after intervening losses.
            const double candidate=std::min(_cwnd, std::max(double(achieved), double(_wireMtu)));
            const bool intervene=_qaNoCut && (!_qaNoCutTime || now==_qaNoCutTime);
            _lastQa=QaObservation();
            _lastQa.time=now;_lastQa.start=_qaEpochStart;_lastQa.end=_epoch.endTime;
            _lastQa.rawAchieved=_epoch.achievedBytes;_lastQa.achieved=achieved;
            _lastQa.inflight=_inflight;_lastQa.ignoreBytes=_epoch.ignoreBytes;
            _lastQa.ignoredBytes=_epoch.ignoredBytes;_lastQa.delay=delay;
            _lastQa.gate=std::ldexp(_referenceMax,-int(_qaGate));
            _lastQa.before=_cwnd;_lastQa.candidate=candidate;
            _lastQa.trigger=_triggerQuick;_lastQa.loss=loss;_lastQa.skip=skip;
            _lastQa.delayHigh=double(delay)>4.0*_target;
            _lastQa.staleEpoch=now>deadline(_epoch.endTime,epochPeriod());
            _lastQa.wouldShrink=candidate<_cwnd;
            if(!intervene) _cwnd=candidate;
            _lastQa.after=_cwnd;_lastQa.actualShrink=_cwnd<_lastQa.before;
            _lastQa.intervened=intervene && _lastQa.wouldShrink;
            _epoch.ignoreBytes = _inflight;
            _epoch.ignoredBytes = 0;
            _triggerQuick = false;
            _inc = 0;
            _received = 0;
            ++_counts.quick;
            adapted = true;
        }
        _epoch.achievedBytes = 0;
        _epoch.endTime = deadline(now, epochPeriod());
        _qaEpochStart=now;
        return adapted;
    }
    uint64_t _networkRtt=0, _baseRtt=0, _linkSpeed=0, _target=0;
    uint64_t _lastAdjust=0, _lastDecrease=0, _fastBytes=0, _received=0;
    uint64_t _receivedTotal=0, _inflight=0;
    uint32_t _wireMtu=0;
    uint8_t _qaGate=3;
    bool _bound=true, _increasing=false, _triggerQuick=false;
    double _cwnd=0, _networkBdp=0, _referenceMax=0, _scaleA=0, _scaleB=0;
    double _alpha=0, _fair=0, _eta=0, _fastScale=0, _inc=0, _avgDelay=0;
    double _initialCwnd=0;
    Counters _counts;
    Epoch _epoch;
    bool _qaNoCut=false;
    uint64_t _qaNoCutTime=0, _qaEpochStart=0;
    QaObservation _lastQa;
};
#endif
