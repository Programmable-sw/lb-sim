#ifndef HTSIM_ROCE_NIC_H
#define HTSIM_ROCE_NIC_H
#include <algorithm>
#include <deque>
#include "queue.h"
#include "eth_pause_packet.h"
#include "fabric_audit.h"

// Pull a packet only when the shared RNIC serializer is free. QPs retain
// their transport state; the NIC owns scheduling, not congestion control.
class RoceNicClient {
public:
    virtual ~RoceNicClient() {}
    virtual bool nicEligible() = 0;
    virtual simtime_picosec nicNextTime() const = 0;
    virtual bool nicSend() = 0;
    virtual bool nicAuditPending() const { return false; }
    virtual void conflictNicState(bool, bool) {}
    virtual void a2aNicOwner(uint32_t,bool) {}
};
class RoceNicQueue : public HostQueue {
public:
    RoceNicQueue(linkspeed_bps speed, EventList& e, QueueLogger* logger)
        : HostQueue(speed, memFromPkt(10000), e, logger), _active(NULL),
          _paused(false), _pending(false), _when(0),
          _handle(EventList::nullHandle()), _cursor(0), _control_bytes(0) {}
    void addProducer(RoceNicClient& p) { _producers.push_back(&p); }
    // Passive subscribers only; never changes arbitration/cursor/events.
    void observeClient(RoceNicClient& p,bool on) {
        auto i=std::find(_observers.begin(),_observers.end(),&p);
        if(on && i==_observers.end())_observers.push_back(&p);
        if(!on && i!=_observers.end())_observers.erase(i);
        if(on)p.conflictNicState(_paused,_active!=NULL);
        auditState();
    }
    void auditPendingChanged() { auditState(); } // observation, no wake/event
    void wake(simtime_picosec when) {
        auditState();
        if (_active) return; // completion of the current packet will arbitrate
        when = std::max(when, eventlist().now());
        if (_pending && when >= _when) return;
        if (_pending) eventlist().cancelPendingSourceByHandle(*this, _handle);
        _when = when;
        _handle = eventlist().sourceIsPendingGetHandle(*this, when);
        _pending = true;
    }
    void receivePacket(Packet& p) {
        if (p.type() == ETH_PAUSE) {
            EthPausePacket& pause = static_cast<EthPausePacket&>(p);
            _paused = pause.sleepTime() != 0;
            for (PacketSink* sender : _senders) {
                EthPausePacket* copy = EthPausePacket::newpkt(pause.sleepTime(), pause.senderID());
                copy->setPausedClass(pause.getPausedClass());
                sender->receivePacket(*copy);
            }
            p.free(); wake(eventlist().now()); return;
        }
        p.flow().logTraffic(p, *this, TrafficLogger::PKT_ARRIVE);
        if (_logger) _logger->logQueue(*this, QueueLogger::PKT_ENQUEUE, p);
        if (p.type() == ROCE) {
            // Data is generated synchronously by the selected QP, never queued
            // behind another data packet or while PFC is active.
            assert(!_active && !_paused);
            start(p);
        } else {
            if (FabricAudit::enabled() && (p.type()==ROCEACK || p.type()==ROCENACK))
                FabricAudit::instance().control_enqueue(&p,this,nodename(),eventlist().now(),false);
            _control.push_back(&p); _control_bytes += p.size();
            wake(eventlist().now());
        }
    }
    void doNextEvent() {
        _pending = false; _handle = EventList::nullHandle();
        if (_active) {
            Packet* p = _active; _active = NULL;
            if (FabricAudit::enabled() && p->type()==ROCE)
                FabricAudit::instance().data(this,nodename(),3,eventlist().now(),p->size(),drainTime(p),p->flow().background_traffic());
            p->flow().logTraffic(*p, *this, TrafficLogger::PKT_DEPART);
            if (_logger) _logger->logQueue(*this, QueueLogger::PKT_SERVICE, *p);
            p->sendOn();
        }
        auditState();
        if (!_control.empty()) {
            Packet* p = _control.front(); _control.pop_front();
            _control_bytes -= p->size(); start(*p); return;
        }
        if (_paused) return;
        simtime_picosec earliest = ~simtime_picosec(0);
        const size_t count = _producers.size();
        for (size_t offset = 0; offset < count; ++offset) {
            const size_t index = (_cursor + offset) % count;
            RoceNicClient& p = *_producers[index];
            if (!p.nicEligible()) continue;
            if (p.nicNextTime() > eventlist().now()) {
                earliest = std::min(earliest, p.nicNextTime()); continue;
            }
            if (p.nicSend()) { _cursor = (index + 1) % count; auditState(); return; }
        }
        if (earliest != ~simtime_picosec(0)) wake(earliest);
    }
    mem_b queuesize() const { return _control_bytes + (_active ? _active->size() : 0); }
    simtime_picosec serviceTime(Packet&) { return _active ? _when - eventlist().now() : 0; }
private:
    void auditState() {
        for (RoceNicClient* producer : _observers) {
            producer->a2aNicOwner(_active?_active->flow_id():0,_active && _active->type()==ROCE);
            producer->conflictNicState(_paused, _active != NULL);
        }
        if (!FabricAudit::enabled() || (!A2aQaAudit::enabled() && !_paused && !_audit_was_paused)) return;
        bool pending=false;
        const auto& candidates=A2aQaAudit::enabled()?_observers:_producers;
        if (_paused || A2aQaAudit::enabled()) for(const RoceNicClient* producer:candidates)
            if (producer->nicAuditPending()) { pending=true; break; }
        FabricAudit::instance().state(this,nodename(),3,eventlist().now(),_paused,pending,!_active);
        _audit_was_paused=_paused;
    }
    bool _audit_was_paused=false;
    void start(Packet& p) {
        assert(!_active);
        _active = &p;
        if (FabricAudit::enabled() && (p.type()==ROCEACK || p.type()==ROCENACK))
            FabricAudit::instance().control_start(&p,this,nodename(),eventlist().now(),false,0);
        auditState();
        _when = eventlist().now() + drainTime(&p);
        _handle = eventlist().sourceIsPendingGetHandle(*this, _when);
        _pending = true;
        log_packet_send(drainTime(&p));
    }
    Packet* _active;
    bool _paused, _pending;
    simtime_picosec _when;
    EventList::Handle _handle;
    size_t _cursor;
    mem_b _control_bytes;
    std::vector<RoceNicClient*> _producers;
    std::vector<RoceNicClient*> _observers;
    std::deque<Packet*> _control;
};
#endif
