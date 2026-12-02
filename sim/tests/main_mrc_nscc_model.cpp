#include "../mrc_nscc.h"
#include <cmath>
#include <cstdlib>
#include <iostream>
#include <string>

static void expect(bool ok, const char* message) {
    if (!ok) { std::cerr << "FAIL: " << message << '\n'; std::exit(1); }
}
static void near(double actual, double expected, const char* message) {
    if (!std::isfinite(actual) || !std::isfinite(expected) ||
        std::fabs(actual - expected) > 1e-7 * std::max(1.0, std::fabs(expected))) {
        std::cerr << "FAIL: " << message << " actual=" << actual
                  << " expected=" << expected << '\n'; std::exit(1);
    }
}
static MrcNscc model(double initial = 16000, bool bound = true,
                     uint32_t wire = 1064) {
    MrcNscc cc;
    cc.configure(12000000, 100000000000ULL, 5000000, 1000,
                 initial, 0, wire, 3, bound);
    return cc;
}
int main(int argc, char** argv) {
    const std::string scenario = argc > 1 ? argv[1] : "all";
    if (scenario != "all" && scenario != "scaling" && scenario != "adjustment" &&
        scenario != "fast" && scenario != "decrease" && scenario != "quick" &&
        scenario != "receipt" && scenario != "duplicate_signal") {
        std::cerr << "unknown scenario: " << scenario << '\n';
        return 2;
    }
    if (scenario == "all" || scenario == "scaling") {
        MrcNscc cc = model();
        near(cc.networkBdpBytes(), 150000, "100G * 12us network BDP");
        near(cc.referenceBdpBytes(), 150000, "reference BDP");
        near(cc.scalingFactorA(), 1, "A uses configured network BDP");
        near(cc.scalingFactorB(), 5.0 / 12, "B uses configured target delay");
        near(cc.maxCwndBytes(), 225000, "reference 1.5 BDP maximum");
        for (unsigned i = 0; i < 2000; ++i)
            cc.onAck(i * 12000000ULL, false, 1000, 1012000000, 0);
        near(cc.scalingFactorA(), 1, "congested RTT must never amplify A");
        expect(cc.cwndBytes() <= 225000, "principled reference BDP bound");
        MrcNscc uncapped;
        // Close QA's low-goodput gate to isolate uncapped fair-growth scaling.
        uncapped.configure(12000000, 100000000000ULL, 5000000, 1000,
                           16000, 0, 1064, 63, false);
        for (unsigned i = 0; i < 1000; ++i)
            uncapped.onAck(i * 12000000ULL, false, 1000, 1012000000, 0);
        near(uncapped.scalingFactorA(), 1, "uncapped model also fixes RTT scaling");
        expect(uncapped.cwndBytes() > 16000 && uncapped.cwndBytes() < 300000,
               "uncapped prolonged RTT grows with fixed fair credit, not RTT ratio");
        MrcNscc other;
        other.configure(24000000, 400000000000ULL, 5000000, 1000, 16000, 0);
        near(other.scalingFactorA(), 8, "network bandwidth and RTT both scale A");
    }
    if (scenario == "all" || scenario == "adjustment") {
        MrcNscc cc = model();
        for (unsigned i = 1; i <= 8; ++i)
            cc.onAck(i, false, 1000, 14000000, 0);
        near(cc.cwndBytes(), 16000, "growth remains batched through eight ACKs");
        cc.onAck(9, false, 1000, 14000000, 0);
        near(cc.cwndBytes(), 16562.5, "nine ACK proportional fixture");
        expect(cc.counters().adjustments == 1, "byte threshold fulfillment");
        cc = model();
        cc.onAck(12000000, false, 1000, 14000000, 0);
        near(cc.cwndBytes(), 16212.5, "RTT boundary adds accumulated growth and eta");
        cc = model();
        cc.onAck(12000000, false, 1000, 20000000, 0);
        near(cc.cwndBytes(), 16462.5, "fair increase fixture");
        expect(cc.counters().fair == 1 && cc.counters().proportional == 0,
               "fair and proportional are exclusive");
    }
    if (scenario == "all" || scenario == "fast") {
        MrcNscc cc = model(4000, false, 1000);
        for (unsigned i = 0; i < 4; ++i) cc.onAck(0, false, 1000, 12000000, 0);
        const double pending = cc.accumulatedIncrease();
        cc.onAck(0, false, 1000, 12000000, 0);
        near(cc.cwndBytes(), 4250, "fast increase adds .25 A per acknowledged byte");
        near(cc.accumulatedIncrease(), pending, "fast ACK adds no proportional credit");
        expect(cc.counters().fast == 1 && cc.counters().proportional == 4,
               "fast and proportional count ACK exclusively");
        const double cwnd = cc.cwndBytes();
        cc.onAck(100000000, false, 0, 12000000, 0);
        near(cc.cwndBytes(), cwnd, "duplicate ACK causes no growth or eta");
        expect(cc.counters().fast == 1, "duplicate cannot advance fast increase");
    }
    if (scenario == "all" || scenario == "decrease") {
        MrcNscc cc = model();
        for (unsigned i = 0; i < 80; ++i)
            cc.onAck(i * 1000, true, 1000, 22000000, 0);
        const double avg = cc.averageDelay();
        expect(avg > 5000000, "ECN delay EWMA builds from zero");
        cc.onAck(12000001, true, 1000, 22000000, 0);
        const double expected = 16000 * std::max(1 - .8 *
            (cc.averageDelay() - 5000000) / cc.averageDelay(), .5) + 150;
        near(cc.cwndBytes(), expected, "reference EWMA multiplicative decrease");
        expect(cc.counters().multiplicative == 1, "decrease occurs once beyond base RTT");
        const double before = cc.cwndBytes();
        cc.onAck(12000002, true, 1000, 22000000, 0);
        near(cc.cwndBytes(), before, "base RTT guard blocks repeated decrease");
        cc = model();
        cc.onAck(1, true, 1000, 14000000, 0);
        near(cc.cwndBytes(), 16000, "marked low delay holds window");
    }
    if (scenario == "all" || scenario == "quick") {
        MrcNscc cc = model(16000);
        cc.onSend(0, 10000);
        cc.onAck(1000000, true, 1000, 14000000, 9000);
        cc.onAck(2000000, true, 1000, 14000000, 8000);
        cc.onLoss(18000000, 1000, 7000);
        near(cc.cwndBytes(), 2000, "QA uses only completed epoch unique goodput");
        expect(cc.counters().quick == 1, "QA counter");
        expect(cc.epoch().achievedBytes == 0 && cc.epoch().ignoreBytes == 7000,
               "QA resets epoch and snapshots remaining inflight");
        cc.onAck(18000001, true, 1000, 22000000, 6000);
        near(cc.cwndBytes(), 2000, "QA ignores congested old inflight feedback");
        expect(cc.epoch().ignoredBytes == 1000, "ACK drains ignore budget");
        cc.onAck(60000000, true, 1000, 22000000, 5000);
        expect(cc.epoch().achievedBytes == 1000,
               "ignore phase must also discard expired goodput");
        MrcNscc idle = model();
        idle.onAck(1, true, 1000, 14000000, 0);
        idle.onAck(1000000000, false, 1000, 14000000, 0);
        expect(idle.epoch().achievedBytes == 1000,
               "idle rollover excludes lifetime delivered bytes");
        MrcNscc gated = model();
        for (unsigned i = 0; i < 30; ++i)
            gated.onAck(i, true, 1000, 14000000, 0);
        gated.onLoss(18000000, 1000, 0);
        expect(gated.counters().quick == 0, "high goodput must fail 1/8 BDP gate");
        near(gated.cwndBytes(), 15000, "non-QA loss subtracts failed payload bytes");
        MrcNscc small = model(16000);
        for (unsigned i = 0; i < 10; ++i)
            small.onAck(i, true, 1000, 14000000, 0);
        for (unsigned i = 1; i <= 12; ++i)
            small.onLoss(i * 1000, 1000, 0);
        small.onLoss(18000000, 1000, 0);
        expect(small.counters().quick == 1 && small.cwndBytes() <= 4000,
               "QA cannot increase a window reduced below epoch goodput");
    }
    if (scenario == "all" || scenario == "duplicate_signal") {
        MrcNscc cc = model();
        for (unsigned i = 0; i < 80; ++i)
            cc.onAck(i * 1000, true, 1000, 22000000, 0);
        const uint64_t received = cc.receivedBytes();
        const uint64_t adjustments = cc.counters().adjustments;
        const uint64_t goodput = cc.epoch().achievedBytes;
        cc.onAck(12000001, true, 0, 22000000, 0);
        const double expected = 16000 * std::max(1 - .8 *
            (cc.averageDelay() - 5000000) / cc.averageDelay(), .5);
        near(cc.cwndBytes(), expected,
             "marked duplicate with valid RTT performs MD without eta");
        expect(cc.counters().multiplicative == 1,
               "marked duplicate preserves valid congestion feedback");
        expect(cc.receivedBytes() == received && cc.epoch().achievedBytes == goodput,
               "marked duplicate cannot create delivered bytes");
        expect(cc.counters().adjustments == adjustments,
               "marked duplicate cannot fulfill growth or eta");
        const double before = cc.cwndBytes();
        cc.onAck(12000002, true, 0, 22000000, 0);
        near(cc.cwndBytes(), before, "duplicate MD obeys once per base RTT guard");
        expect(cc.counters().multiplicative == 1, "duplicate MD guard counter");
        cc.onAck(25000003, true, 0, 0, 0);
        near(cc.cwndBytes(), before, "duplicate with no RTT sample is no feedback");
        MrcNscc qa = model();
        qa.onReceipt(1, 2000, 8000);
        qa.onAck(18000000, true, 0, 37000000, 8000);
        near(qa.cwndBytes(), 2000, "high-delay duplicate can trigger bounded QA");
        expect(qa.counters().quick == 1 && qa.receivedBytes() == 2000 &&
               qa.epoch().achievedBytes == 0,
               "duplicate QA must not count receipt bytes");
        expect(qa.epoch().ignoreBytes == 8000 && qa.epoch().ignoredBytes == 0,
               "duplicate QA snapshots actual remaining inflight");
        MrcNscc clean = model();
        clean.onAck(12000001, false, 0, 12000000, 0);
        near(clean.cwndBytes(), 16000, "clean duplicate cannot grow or receive eta");
        expect(clean.counters().adjustments == 0 &&
               clean.counters().proportional == 0 && clean.counters().fast == 0,
               "clean duplicate cannot enter growth accounting");
    }
    if (scenario == "all" || scenario == "receipt") {
        MrcNscc cc = model();
        cc.onSend(0, 12000);
        cc.onReceipt(1, 2000, 10000);
        expect(cc.receivedBytes() == 2000 && cc.epoch().achievedBytes == 2000,
               "NACK cumulative/SACK receipt counts unique delivered goodput");
        near(cc.cwndBytes(), 16000, "receipt-only feedback creates no clean-ACK growth");
        near(cc.accumulatedIncrease(), 0, "receipt-only feedback creates no growth credit");
        cc.onReceipt(12000000, 1000, 9000);
        near(cc.cwndBytes(), 16000, "receipt-only feedback cannot fulfill eta");
        cc.onReceipt(18000000, 1000, 8000);
        expect(cc.epoch().achievedBytes == 1000,
               "receipt-only feedback rolls bounded goodput epoch");
        cc.onReceipt(19000000, 0, 8000);
        expect(cc.receivedBytes() == 4000 && cc.epoch().achievedBytes == 1000,
               "duplicate receipt must not count delivered bytes twice");
        expect(cc.counters().fair == 0 && cc.counters().proportional == 0 &&
               cc.counters().fast == 0 && cc.counters().adjustments == 0,
               "receipt-only feedback does not enter ACK growth branches");
        MrcNscc combined = model();
        combined.onReceipt(1, 2000, 10000);
        combined.onLoss(18000000, 1000, 7000, 3000);
        near(combined.cwndBytes(), 2000, "combined loss uses completed epoch only");
        expect(combined.receivedBytes() == 5000 &&
               combined.epoch().achievedBytes == 3000,
               "combined receipt credit belongs to current epoch");
        expect(combined.epoch().ignoreBytes == 7000 &&
               combined.epoch().ignoredBytes == 0,
               "combined receipt cannot drain newly snapshotted ignore budget");
        combined.onReceipt(18000001, 1000, 6000);
        expect(combined.epoch().ignoredBytes == 1000,
               "later receipt drains ignore budget once");
        near(combined.cwndBytes(), 2000, "receipt during ignore phase holds cwnd");
    }
    std::cout << "RESULT scenario=" << scenario << " pass=1\n";
}
