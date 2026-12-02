// -*- c-basic-offset: 4; indent-tabs-mode: nil -*-        
#include <math.h>
#include <stdlib.h>
#include <iostream>
#include <sstream>
#include "switch.h"
#include "hpccpacket.h"
#include "queue_lossless_output.h"
#include "rng.h"
#include "queue_lossless_input.h"
#include "shared_buffer.h"
#include "fabric_audit.h"
#include "mrc_glb_experiment.h"
#include "rocepacket.h"
#include "sglbpacket.h"

void LosslessOutputQueue::auditState() {
    if (!FabricAudit::enabled()) return;
    for (unsigned pg=1;pg<PFC_CLASSES;++pg) {
        if (!_paused_classes[pg] && !_audit_was_paused[pg]) continue;
        const bool backlog=_pg_packets[pg].size() >
            (int)(_sending && _servicing_pg==pg);
        FabricAudit::instance().state(this,nodename(),pg,eventlist().now(),
            _paused_classes[pg],backlog,!_sending);
        _audit_was_paused[pg]=_paused_classes[pg];
    }
}

uint64_t LosslessOutputQueue::_active_paused_classes = 0;
uint64_t LosslessOutputQueue::_peak_paused_classes = 0;
simtime_picosec LosslessOutputQueue::_first_ecn_mark_ps = UINT64_MAX;

LosslessOutputQueue::LosslessOutputQueue(linkspeed_bps bitrate, mem_b maxsize,
                                         EventList& eventlist, QueueLogger* logger,
                                         int ECN, mem_b Kmin, mem_b Kmax)
    : LosslessOutputQueue(bitrate, maxsize, eventlist, logger, ECN, Kmin, Kmax,
                          false, 1.0) {}

LosslessOutputQueue::LosslessOutputQueue(linkspeed_bps bitrate, mem_b maxsize,
                                         EventList& eventlist, QueueLogger* logger,
                                         int ECN, mem_b Kmin, mem_b Kmax,
                                         double Pmax)
    : LosslessOutputQueue(bitrate, maxsize, eventlist, logger, ECN, Kmin, Kmax,
                          false, Pmax) {}

LosslessOutputQueue::LosslessOutputQueue(linkspeed_bps bitrate, mem_b maxsize,
                                         EventList& eventlist, QueueLogger* logger,
                                         int ECN, mem_b Kmin, mem_b Kmax,
                                         bool shared_buffer)
    : LosslessOutputQueue(bitrate, maxsize, eventlist, logger, ECN, Kmin, Kmax,
                          shared_buffer, 1.0) {}

LosslessOutputQueue::LosslessOutputQueue(linkspeed_bps bitrate, mem_b maxsize,
                                         EventList& eventlist, QueueLogger* logger, int ECN, mem_b Kmin, mem_b Kmax, bool shared_buffer, double Pmax)
    : Queue(bitrate,maxsize,eventlist,logger),
      _servicing_pkt(NULL), _servicing_vq(NULL), _servicing_pg(0),
      _last_data_pg(PFC_CLASSES - 1),
      _overflow_count(0),
      _ecn_marks(0), _trim_count(0), _trim_threshold(0),
      _shared_buffer(shared_buffer)
{
    //assume worst case: PAUSE frame waits for one MSS packet to be sent to other switch, and there is 
    //an MSS just beginning to be sent when PAUSE frame arrives; this means 2 packets per incoming
    //port, and we must have buffering for all ports except this one (assuming no one hop cycles!)

    _sending = 0;
    for (unsigned i = 0; i < PFC_CLASSES; ++i) {
        _paused_classes[i] = false;
        _pfc_timers[i] = new PfcResumeTimer(eventlist, *this, i);
    }

    _ecn_enabled = ECN;
    _ecn_minthresh = Kmin;
    _ecn_maxthresh = Kmax ? Kmax : Kmin;
    _ecn_pmax = std::max(0.0, std::min(1.0, Pmax));
    if (_ecn_maxthresh < _ecn_minthresh)
        _ecn_maxthresh = _ecn_minthresh;
    _txbytes = 0;

    stringstream ss;
    ss << "queue lossless output(" << bitrate/1000000 << "Mb/s," << maxsize << "bytes)";
    _nodename = ss.str();
}

void LosslessOutputQueue::setSwitch(Switch* s) {
    BaseQueue::setSwitch(s);
    if (_shared_buffer) {
        SharedBufferSwitch* shared = dynamic_cast<SharedBufferSwitch*>(s);
        assert(shared);
        shared->shared_register_egress(this);
    }
}

bool LosslessOutputQueue::should_mark_ecn() const {
    if (!_ecn_enabled)
        return false;
    if (_queuesize <= _ecn_minthresh)
        return false;
    if (_ecn_maxthresh <= _ecn_minthresh)
        return true;
    if (_queuesize >= _ecn_maxthresh)
        return true;

    const double probability = _ecn_pmax *
        double(_queuesize - _ecn_minthresh) /
        double(_ecn_maxthresh - _ecn_minthresh);
    return double((uint64_t)wred_random()) / double(0x7fffffffULL) < probability;
}


void
LosslessOutputQueue::receivePacket(Packet& pkt){
    if (pkt.type()==ETH_PAUSE)
        receivePacket(pkt,NULL);
    else {
        LosslessInputQueue* q = pkt.has_ingress_queue() ?
            pkt.get_ingress_queue() : NULL;
        if (q)
            pkt.clear_ingress_queue();
        receivePacket(pkt,dynamic_cast<VirtualQueue*>(q));
    }
}

void
LosslessOutputQueue::receivePacket(Packet& pkt,VirtualQueue* prev) 
{
    //is this a PAUSE frame? 
    if (pkt.type()==ETH_PAUSE){
        EthPausePacket* p = (EthPausePacket*)&pkt;
        const uint32_t pg = p->getPausedClass() < PFC_CLASSES ?
            p->getPausedClass() : PFC_CLASSES - 1;

        if (p->sleepTime()>0){
            if (!_paused_classes[pg]) {
                ++_active_paused_classes;
                if (_active_paused_classes > _peak_paused_classes)
                    _peak_paused_classes = _active_paused_classes;
            }
            _paused_classes[pg] = true;
            eventlist().reschedulePendingSource(*_pfc_timers[pg],
                eventlist().now() + timeFromUs(p->sleepTime()));
        }
        else {
            eventlist().cancelPendingSource(*_pfc_timers[pg]);
            if (_paused_classes[pg] && _active_paused_classes)
                --_active_paused_classes;
            _paused_classes[pg] = false;
            if (_queuesize > 0 && !_sending)
                beginService();
        }
        
        auditState();
        pkt.free();
        return;
    }

    /* normal packet, enqueue it */

    //remember the virtual queue that has sent us this packet; will notify the vq once the packet has left our buffer.
    assert(prev != NULL || LosslessInputQueue::priorityGroup(pkt) == 0);

    pkt.flow().logTraffic(pkt, *this, TrafficLogger::PKT_ARRIVE);


    uint32_t pg = LosslessInputQueue::priorityGroup(pkt);
    if (_trim_threshold && !pkt.header_only() &&
        _queuesize + pkt.size() > _trim_threshold) {
        const uint64_t original_size = pkt.size();
        pkt.set_trim_is_lh(is_last_hop());
        pkt.strip_payload();
        ++_trim_count;
        pkt.flow().logTraffic(pkt, *this, TrafficLogger::PKT_TRIM);
        if (_logger) _logger->logQueue(*this, QueueLogger::PKT_TRIM, pkt);
        LosslessInputQueue* ingress = dynamic_cast<LosslessInputQueue*>(prev);
        if (ingress)
            ingress->accountTrimmedBytes(original_size - pkt.size());
        pg = LosslessInputQueue::priorityGroup(pkt);
    }
    if (_shared_buffer && pg != 0) {
        LosslessInputQueue* ingress = dynamic_cast<LosslessInputQueue*>(prev);
        assert(ingress);
        SharedBufferSwitch* ft_switch = dynamic_cast<SharedBufferSwitch*>(_switch);
        // ns-3 accounts the complete packet held by the switch.  Its workload
        // size is the 4096-byte payload; PPP/IP/UDP/SeqTs/INT add 48 bytes.
        const uint64_t mmu_bytes = pkt.size() + 48;
        SharedBufferSwitch::Admission result = ft_switch->shared_admit(
            ingress, pg, this, pg, mmu_bytes);
        if (result != SharedBufferSwitch::ADMIT) {
            ++_overflow_count;
            ingress->discardUnadmitted(pkt);
            pkt.free();
            return;
        }
        ingress->admissionComplete(pkt);
    }

    Packet* pkt_p = &pkt;
    VirtualQueue* vq = prev;
    _pg_packets[pg].push(pkt_p);
    _pg_vqs[pg].push(vq);

    _queuesize += pkt.size();
    if(FabricAudit::queueEnabled())FabricAudit::instance().queueChange(
        this,nodename(),pg,eventlist().now(),pkt.size(),false);
    if(FabricAudit::queueEnabled() && pkt.type()==ROCE && !pkt.flow().background_traffic() &&
       MrcGlbExperiment::trace(pkt.flow_id()) && _paused_classes[pg]) {
        const auto& data=static_cast<const RocePacket&>(pkt);
        cout<<"ConflictPortHeld time_ps="<<eventlist().now()<<" flowid="<<pkt.flow_id()<<" psn="<<data.seqno()
            <<" attempt="<<unsigned(data.attempt_id())<<" port="<<FabricAudit::label(nodename())<<" pg="<<pg
            <<" queue_bytes="<<_queuesize<<endl;
    }
    if (FabricAudit::enabled() &&
        (pkt.type()==ROCEACK || pkt.type()==ROCENACK || pkt.type()==SGLB_GCN)) {
        FabricAudit::instance().control_enqueue(&pkt,this,nodename(),eventlist().now(),
            !_sending && _queuesize > pkt.size());
    }
    notify_activity(pkt);

    if (_queuesize > _maxsize){
        _overflow_count++;
        cout << " Queue " << _name << " LOSSLESS not working! I should have dropped this packet" << _queuesize / Packet::data_packet_size() << endl;
    }

    if (_logger) 
        _logger->logQueue(*this, QueueLogger::PKT_ENQUEUE, pkt);

    // Nonempty does not imply busy: all queued data may be PFC-paused.
    // Let the existing PG scheduler find any newly serviceable priority.
    if (!_sending) {
        beginService();
    }
    auditState();
}

void LosslessOutputQueue::beginService(){
    assert(!_sending);
    int selected = -1;
    if (!_pg_packets[0].empty()) {
        selected = 0;
    } else {
        for (uint32_t offset = 1; offset < PFC_CLASSES; ++offset) {
            const uint32_t pg = 1 + ((_last_data_pg - 1 + offset) %
                                      (PFC_CLASSES - 1));
            if (!_paused_classes[pg] && !_pg_packets[pg].empty()) {
                selected = (int)pg;
                break;
            }
        }
    }
    if (selected < 0) { auditState(); return; }
    _servicing_pg = (uint32_t)selected;
    if (_servicing_pg) _last_data_pg = _servicing_pg;
    _servicing_pkt = _pg_packets[_servicing_pg].next_to_pop();
    _servicing_vq = _pg_vqs[_servicing_pg].next_to_pop();
    assert(_servicing_pkt);
    _sending = 1;
    if (FabricAudit::enabled() &&
        (_servicing_pkt->type()==ROCEACK || _servicing_pkt->type()==ROCENACK || _servicing_pkt->type()==SGLB_GCN)) {
        const bool gcn=_servicing_pkt->type()==SGLB_GCN;
        const uint64_t generated=gcn ? static_cast<SglbGcnPacket*>(_servicing_pkt)->generated_at() : 0;
        FabricAudit::instance().control_start(_servicing_pkt,this,nodename(),eventlist().now(),gcn,generated);
    }
    auditState();
    eventlist().sourceIsPendingRel(*this, drainTime(_servicing_pkt));
}

void LosslessOutputQueue::PfcResumeTimer::doNextEvent() {
    _queue.pauseTimerExpired(_pg);
}

void LosslessOutputQueue::pauseTimerExpired(uint32_t pg) {
    if (pg >= PFC_CLASSES || !_paused_classes[pg]) return;
    if (_active_paused_classes) --_active_paused_classes;
    _paused_classes[pg] = false;
    if (_queuesize > 0 && !_sending) beginService();
    auditState();
}

void LosslessOutputQueue::completeService(){
    assert(_sending && _servicing_pkt);
    Packet* pkt = _pg_packets[_servicing_pg].pop();
    VirtualQueue* q = _pg_vqs[_servicing_pg].pop();
    assert(pkt == _servicing_pkt && q == _servicing_vq);

    if (pkt->type()==HPCC){
        //HPPC INT information adding to packet
        HPCCPacket* h = dynamic_cast<HPCCPacket*>(pkt);
        assert(h->_int_hop<5);

        h->_int_info[h->_int_hop]._queuesize = _queuesize;
        h->_int_info[h->_int_hop]._ts = eventlist().now();

        if (_switch){
            h->_int_info[h->_int_hop]._switchID = _switch->getID();
            h->_int_info[h->_int_hop]._type = _switch->getType();
        }

        h->_int_info[h->_int_hop]._txbytes = _txbytes;
        h->_int_info[h->_int_hop]._linkrate = _bitrate;

        h->_int_hop++;
    }   

    const uint32_t pg = LosslessInputQueue::priorityGroup(*pkt);
    bool mark_ecn = false;
    if (_shared_buffer && pg != 0) {
        LosslessInputQueue* ingress = dynamic_cast<LosslessInputQueue*>(q);
        assert(ingress);
        SharedBufferSwitch* ft_switch = dynamic_cast<SharedBufferSwitch*>(_switch);
        const double sample = double((uint64_t)wred_random()) /
            double(0x7fffffffULL);
        ft_switch->shared_release(ingress, pg, this, pg, pkt->size() + 48);
        mark_ecn = _ecn_enabled && ft_switch->shared_should_mark_ecn(this, pg,
            _ecn_minthresh, _ecn_maxthresh, _ecn_pmax, sample);
    } else {
        mark_ecn = should_mark_ecn();
    }
    _queuesize -= pkt->size();
    if(FabricAudit::queueEnabled())FabricAudit::instance().queueChange(
        this,nodename(),pg,eventlist().now(),-int64_t(pkt->size()),mark_ecn);
    if (mark_ecn) {
        if (_first_ecn_mark_ps == UINT64_MAX)
            _first_ecn_mark_ps = eventlist().now();
        pkt->set_flags(pkt->flags() | ECN_CE);
        _ecn_marks++;
        if(FabricAudit::queueEnabled() && pkt->type()==ROCE && !pkt->flow().background_traffic() && MrcGlbExperiment::trace(pkt->flow_id())) {
            const auto& data=static_cast<const RocePacket&>(*pkt);
            cout<<"ConflictPacketEcn time_ps="<<eventlist().now()<<" flowid="<<pkt->flow_id()<<" psn="<<data.seqno()
                <<" attempt="<<unsigned(data.attempt_id())<<" port="<<FabricAudit::label(nodename())<<" pg="<<pg<<" queue_bytes="<<_queuesize<<endl;
        }
    }
    _txbytes += pkt->size();
    if (FabricAudit::enabled() && pkt->type()==ROCE)
        FabricAudit::instance().data(this,nodename(),pg,eventlist().now(),pkt->size(),drainTime(pkt),pkt->flow().background_traffic());

    pkt->flow().logTraffic(*pkt, *this, TrafficLogger::PKT_DEPART);

    if (_logger) _logger->logQueue(*this, QueueLogger::PKT_SERVICE, *pkt);

    //tell the virtual input queue this packet is done!
    if (q)
        q->completedService(*pkt);

    //this is used for bandwidth utilization tracking. 
    log_packet_send(drainTime(pkt));
    notify_activity(*pkt, drainTime(pkt));

    //if (((uint64_t)timeAsUs(eventlist().now()))%5==0)
    //    cout << "Queue bandwidth utilization " << average_utilization() << "%" << endl;

    /* tell the packet to move on to the next pipe */
    pkt->sendOn();

    _sending = 0;
    _servicing_pkt = NULL;
    _servicing_vq = NULL;
    if (_queuesize > 0) beginService();
    auditState();
}
