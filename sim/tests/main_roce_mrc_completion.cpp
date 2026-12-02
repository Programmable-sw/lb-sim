#include "config.h"
#include <array>
#include <cstdlib>
#include <iostream>
#include <list>
#include <map>
#include <set>
#include <sstream>
#include <vector>
#define private public
#include "roce.h"
#undef private
#include "pipe.h"

static void require(bool ok, const char* message) {
    if (!ok) { std::cerr << "FAIL " << message << std::endl; std::exit(1); }
}
class Advance : public EventSource {
public:
    Advance(EventList& e) : EventSource(e, "advance") {}
    void doNextEvent() {}
};
class Capture : public PacketSink {
public:
    std::vector<uint64_t> psns;
    void receivePacket(Packet& p) { psns.push_back(((RocePacket&)p).seqno()); p.free(); }
    const std::string& nodename() { static std::string n("capture"); return n; }
};
class Impair : public PacketSink {
public:
    explicit Impair(bool ack = false) : ack_path(ack), tail(false), reorder(NULL) {}
    std::set<uint32_t> dropped;
    bool ack_path;
    bool tail;
    Pipe* reorder;
    void receivePacket(Packet& p) {
        bool lose = ack_path ? p.type() == ROCEACK &&
            (!tail || ((RoceAck&)p).ackno() == 130*MSS_VALUE) :
            p.type() == ROCE && ((RocePacket&)p).seqno() == (tail ? 129*MSS_VALUE+1 : 1);
        if (lose && dropped.insert(p.flow_id()).second) { p.free(); return; }
        if (reorder && p.type() == ROCE &&
            (((RocePacket&)p).seqno()-1)/MSS_VALUE % 17 == 16) {
            reorder->receivePacket(p); return;
        }
        p.sendOn();
    }
    const std::string& nodename() { static std::string n("first_loss"); return n; }
    static const uint32_t MSS_VALUE = 4096;
};
static const uint32_t MSS = 4096;
static void configure() {
    Packet::set_packet_size(MSS);
    RoceSrc::setLoadBalancing(RoceSrc::LB_MRC);
    RoceSrc::setCongestionControl(RoceSrc::CC_NSCC);
    RoceSrc::setReceiveMode(RoceSrc::RX_SP_RETX_QUEUE);
    RoceSrc::setTransportSemantics(RoceSrc::TRANSPORT_SACK);
    RoceSrc::setSackBitmapBits(64);
    RoceSrc::setCcInitialWindow(86);
    RoceSrc::setCcMaxWindow(0);
    RoceSrc::setMinRTO(200);
    RoceSrc::setHighRTO(0);
    RoceSrc::setPathEntropySize(8);
}
int main(int argc, char** argv) {
    require(argc == 2, "scenario required");
    configure();
    const std::string scenario(argv[1]);
    EventList e; e.setEndtime(timeFromUs(1000.0));
    if (scenario == "deadline" || scenario == "range" || scenario == "wrap" ||
        scenario == "nack_completion" || scenario == "stale") {
        Capture capture; Route out; out.push_back(&capture);
        RoceSrc src(NULL, NULL, e, speedFromGbps(400));
        src._flow_started = true; src._route = &out;
        src._state_send = RoceSrc::PAUSED;
        src._flow_size = 130 * MSS;
        src._highest_sent = ((scenario == "deadline" || scenario == "nack_completion" || scenario == "stale") ? 130 : 64) * MSS;
        for (uint64_t psn = 1; psn <= src._highest_sent; psn += MSS)
            src.bounded_note_new_send(psn);
        if (scenario == "stale") {
            src.init_mrc_paths(8);
            src.bounded_queue_failure(1, 0);
            uint8_t attempt = 0; bool reserve = false;
            require(src.bounded_begin_retransmission(1, attempt, reserve), "fixture retx failed");
            Advance advance(e); e.sourceIsPending(advance, timeFromUs(3.0)); e.doNextEvent();
            src._mrc_seq_sent_at[1] = timeFromUs(2.0);
            RoceNack* old = RoceNack::newpkt(src._flow, out, 0);
            old->set_reason(RoceNack::OVERFLOW); old->set_missing_psn(1);
            old->set_ts(timeFromUs(1.0));
            const auto inflight = src._bounded_inflight_pkts;
            src.processNack(*old); old->free();
            require(src._bounded_inflight_pkts == inflight && src._rtx_queue.empty(),
                    "stale OOR NACK invalidated newer retransmission");
            RoceNack* current = RoceNack::newpkt(src._flow, out, 0);
            current->set_reason(RoceNack::OVERFLOW); current->set_missing_psn(1);
            current->set_ts(timeFromUs(2.0)); src.processNack(*current); current->free();
            require(src._rtx_queue.size() == 1, "current failure not queued");
            RoceAck* ack = RoceAck::newpkt(src._flow, out, MSS);
            ack->set_delivered_psn(1); ack->set_ts(timeFromUs(2.0));
            src.processAck(*ack); ack->free();
            require(src._rtx_queue.empty() && src._bounded_unique_acks == 1,
                    "positive ACK did not cancel pending retransmission exactly once");
        } else if (scenario == "nack_completion") {
            RoceNack* n = RoceNack::newpkt(src._flow, out, src._flow_size);
            n->set_reason(RoceNack::TRIM); n->set_missing_psn(1); n->set_attempt_id(0);
            src.processNack(*n); n->free();
            require(src.done(), "final cumulative NACK did not finish MRC QP");
        } else if (scenario == "deadline") {
            src.reset_rtx_timeout(); const auto deadline = src._rtx_timeout;
            Advance advance(e); e.sourceIsPending(advance, timeFromUs(10.0));
            e.doNextEvent();
            for (int repeat = 0; repeat < 10; ++repeat) {
                RoceNack* n = RoceNack::newpkt(src._flow, out, 0);
                n->set_reason(RoceNack::OVERFLOW); n->set_missing_psn(64*MSS+1);
                src.processNack(*n); n->free();
            }
            require(src._rtx_timeout == deadline, "high-PSN NACK postponed oldest hole deadline");
            require(src._rtx_queue.size() == 1, "duplicate NACK queued duplicate retransmits");
            require(!src.send_packet(), "out-of-range rejected packet immediately retransmitted");
            src._bounded_recovery_inflight_bytes = 0;
            src.rtx_timer_hook(deadline, timeFromUs(20.0));
            require(src._rtx_queue._seqs.count(1), "oldest hole not queued on timeout");
        } else {
            for (uint64_t psn = MSS+1; psn <= 64*MSS; psn += MSS)
                src.bounded_mark_acked(psn);
            if (scenario == "wrap") {
                // Extended byte PSNs straddle the 24-bit wire packet PSN wrap.
                const uint64_t offset = ((1ULL<<24)-16) * MSS;
                src._bounded_packets.clear(); src._bounded_inflight_pkts = 0;
                src._last_acked = offset; src._highest_sent = offset+64*MSS;
                src._flow_size = offset+130*MSS;
                src.bounded_note_new_send(offset+1);
            }
            require(!src.send_packet(), "SACK credit allowed a new PSN beyond receiver range");
            src.bounded_queue_failure(src._last_acked+1, 0);
            require(src.send_packet(), "receiver range blocked lowest-hole retransmission");
            require(capture.psns.back() == src._last_acked+1, "wrong hole retransmitted");
        }
    } else {
        const unsigned count = scenario == "two_qp" ? 2 : 1;
        require(scenario == "first_loss" || scenario == "two_qp" || scenario == "ack_loss" ||
                scenario == "tail_loss" || scenario == "tail_ack_loss",
                "unknown scenario");
        Impair data_loss, ack_loss(true);
        Pipe forward(timeFromUs(1.0), e), reverse(timeFromUs(1.0), e);
        Pipe reorder(timeFromUs(5.0), e);
        data_loss.tail = scenario == "tail_loss";
        ack_loss.tail = scenario == "tail_ack_loss";
        if (scenario == "two_qp") data_loss.reorder = &reorder;
        RoceRtxTimerScanner scanner(timeFromUs(20.0), e);
        std::vector<RoceSrc*> sources;
        for (unsigned i = 0; i < count; ++i) {
            auto* src = new RoceSrc(NULL, NULL, e, speedFromGbps(400));
            auto* sink = new RoceSink();
            src->set_src(i); src->set_dst(10+i); src->set_flowsize(130*MSS);
            src->set_flowid(i+1);
            auto* out = new Route(); out->push_back(&forward);
            if (scenario != "ack_loss" && scenario != "tail_ack_loss") out->push_back(&data_loss);
            out->push_back(sink);
            auto* back = new Route(); back->push_back(&reverse);
            if (scenario == "ack_loss" || scenario == "tail_ack_loss") back->push_back(&ack_loss);
            back->push_back(src);
            scanner.registerRoce(*src); src->connect(out, back, *sink, 0);
            sources.push_back(src);
        }
        while (e.doNextEvent()) {}
        for (auto* src : sources) {
            require(src->done(), "QP failed to complete after first loss");
            require(src->_bounded_inflight_pkts == 0, "completed QP retains inflight");
            require(src->_rtx_queue.empty(), "completed QP retains retransmits");
        }
        std::cout << "completed_qps=" << count << " ";
    }
    std::cout << "RESULT mrc_completion scenario=" << scenario << " pass=1\n";
}
