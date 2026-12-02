// Reuse the existing real-source fixture; do not duplicate transport setup.
#define main bounded_existing_test_main
#include "main_roce_exact_bounded_recovery.cpp"
#undef main
#include <cassert>
struct ConflictAdvance : EventSource {
    explicit ConflictAdvance(EventList& e):EventSource(e,"conflict-advance") {}
    void doNextEvent() {}
};
int main() {
    EventList& events=test_eventlist();
    configure_bounded_transport();
    RoceSrc src=make_bounded_src(events,3,1.0);
    assert(src.bounded_queue_failure(1+2*kMss,0));
    uint8_t attempt=0; bool reserve=false;
    assert(src.bounded_begin_retransmission(1+2*kMss,attempt,reserve) && reserve);
    assert(src.bounded_queue_failure(1,0));
    src._conflict_feedback_psn=1; // Trigger hole differs from actual retired owner.
    assert(src.bounded_expire_recovery_reserve());
    assert(src._conflict_feedback_psn==1+2*kMss);
    RoceSrc waiting=make_bounded_src(events,64,86.0);
    waiting._flow_lb_mode=RoceSrc::LB_MRC;
    waiting._state_send=RoceSrc::READY;
    waiting._flow_size=128*kMss;
    waiting._sack_bitmap_bits=64;
    setenv("HTSIM_CONFLICT_TRACE_FLOWS",std::to_string(waiting.flow_id()).c_str(),1);
    std::ostringstream trace;
    std::streambuf* saved=std::cout.rdbuf(trace.rdbuf());
    waiting.conflictWaitUpdate(); // PSN range alone, initial cwnd still permits data.
    waiting.conflictWaitUpdate(); // Same mask must not produce another transition.
    ConflictAdvance tick(events);
    events.sourceIsPending(tick,100); assert(events.doNextEvent());
    waiting._cc_cwnd_pkts=32; waiting.conflictWaitUpdate(); // cwnd + PSN overlap.
    events.sourceIsPending(tick,200); assert(events.doNextEvent());
    waiting._last_acked=waiting._highest_sent; waiting._bounded_inflight_pkts=0;
    waiting.conflictWaitUpdate();
    waiting.conflictWaitUpdate();
    std::cout.rdbuf(saved);
    assert(waiting._conflict_wait.duration(2)==100);
    assert(waiting._conflict_wait.duration(3)==100);
    std::istringstream lines(trace.str()); std::string line; unsigned count=0;
    while(std::getline(lines,line)) if(line.find("ConflictWaitTransition ")==0) ++count;
    assert(count==3);
    waiting.init_mrc_paths(64);
    const uint32_t ev=waiting._mrc_active[0];
    std::ostringstream evtrace; saved=std::cout.rdbuf(evtrace.rdbuf());
    assert(waiting.mrc_mark_congested(ev,RoceSrc::MRC_CONGESTION_ECN));
    assert(!waiting.mrc_mark_congested(ev,RoceSrc::MRC_CONGESTION_ECN));
    waiting.choose_mrc_skip_ev(64);
    std::cout.rdbuf(saved);
    assert(evtrace.str().find("cause=ECN")!=std::string::npos);
    assert(evtrace.str().find("cause=skip_consumed")!=std::string::npos);
    std::istringstream evlines(evtrace.str()); count=0;
    while(std::getline(evlines,line)) if(line.find("ConflictEvState ")==0) ++count;
    assert(count==2);
    assert(waiting._mrc_evs[ev].state==RoceSrc::MRC_EV_GOOD);
    unsetenv("HTSIM_CONFLICT_TRACE_FLOWS");
}
