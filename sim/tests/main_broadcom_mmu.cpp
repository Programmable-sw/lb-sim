#include <assert.h>
#include <stdint.h>

#include "../broadcom_mmu.h"

static void test_egress_guarantee_and_dynamic_threshold() {
    BroadcomMmu mmu(64 * 1024, 4096, 0.0625, 1.0, 16 * 1024);
    mmu.registerIngressPort(1);
    mmu.registerEgressPort(7);

    assert(mmu.admit(1, 3, 7, 3, 4096) == BroadcomMmu::ADMIT);
    assert(mmu.egressQueueMinBytes(7, 3) == 4096);
    assert(mmu.egressQueueSharedBytes(7, 3) == 0);
    assert(mmu.pauseThresholdBytes(3) > 2 * 4096);

    assert(mmu.admit(1, 3, 7, 3, 4096) == BroadcomMmu::ADMIT);
    assert(mmu.egressQueueSharedBytes(7, 3) == 4095);
    assert(mmu.ingressPgBytes(1, 3) == 8192);

    mmu.release(1, 3, 7, 3, 4096);
    mmu.release(1, 3, 7, 3, 4096);
    assert(mmu.totalIngressBytes() == 0);
    assert(mmu.egressQueueMinBytes(7, 3) == 0);
    assert(mmu.egressQueueSharedBytes(7, 3) == 0);
}

static void test_pg_pause_resume_and_headroom() {
    BroadcomMmu mmu(256 * 1024, 4096, 0.0625, 1.0, 8192);
    mmu.registerIngressPort(2);
    mmu.registerEgressPort(8);

    while (!mmu.shouldPause(2, 3))
        assert(mmu.admit(2, 3, 8, 3, 4096) == BroadcomMmu::ADMIT);
    assert(!mmu.shouldResume(2, 3));

    while (mmu.ingressPgBytes(2, 3) > 8192)
        mmu.release(2, 3, 8, 3, 4096);
    assert(mmu.shouldResume(2, 3));
}

static void test_ports_and_service_pools_are_independent() {
    BroadcomMmu mmu(512 * 1024, 4096, 0.0625, 1.0, 16 * 1024);
    mmu.registerIngressPort(1);
    mmu.registerIngressPort(2);
    mmu.registerEgressPort(5);
    mmu.registerEgressPort(6);
    assert(mmu.admit(1, 1, 5, 1, 4096) == BroadcomMmu::ADMIT);
    assert(mmu.admit(2, 3, 6, 3, 4096) == BroadcomMmu::ADMIT);
    assert(mmu.ingressServicePoolBytes(1) == 4096);
    assert(mmu.ingressServicePoolBytes(0) == 4096);
    assert(mmu.egressServicePoolBytes(1) == 0);
    assert(mmu.egressServicePoolBytes(0) == 0);
}

static void test_ingress_sp_accounting_is_symmetric() {
    BroadcomMmu mmu(512 * 1024, 1048, 0.0625, 1.0, 58288);
    mmu.registerIngressPort(1);
    mmu.registerEgressPort(1);
    assert(mmu.admit(1, 3, 1, 3, 4144) == BroadcomMmu::ADMIT);
    assert(mmu.totalIngressBytes() == 4144);
    assert(mmu.ingressServicePoolBytes(0) == 4144);
    mmu.release(1, 3, 1, 3, 4144);
    assert(mmu.totalIngressBytes() == 0);
    assert(mmu.ingressServicePoolBytes(0) == 0);
}

static void test_dcqcn_wred_curve_uses_pmax() {
    assert(BroadcomMmu::wredMarkProbability(5 * 1024, 5 * 1024,
                                            200 * 1024, 0.01) == 0.0);
    const double midpoint = BroadcomMmu::wredMarkProbability(
        (5 * 1024 + 200 * 1024) / 2, 5 * 1024, 200 * 1024, 0.01);
    assert(midpoint > 0.0049 && midpoint < 0.0051);
    assert(BroadcomMmu::wredMarkProbability(200 * 1024, 5 * 1024,
                                            200 * 1024, 0.01) == 0.01);
    assert(BroadcomMmu::wredMarkProbability(200 * 1024 + 1, 5 * 1024,
                                            200 * 1024, 0.01) == 1.0);
}

static void test_physical_ports_fix_pool_limits_before_traffic() {
    const uint64_t buffer = 9ULL * 1024 * 1024;
    const uint64_t headroom = 108288;
    BroadcomMmu leaf(buffer, 1048, 0.125, 1.0, headroom, 4096);
    leaf.configurePhysicalPorts(12, 12);
    assert(leaf.ingressPortCount() == 12);
    assert(leaf.egressPortCount() == 12);
    assert(leaf.reservedBytes() == 12ULL * 8 * 1048);
    assert(leaf.aggregateHeadroomBytes() == 12ULL * headroom);
    assert(leaf.ingressPoolLimitBytes() ==
           buffer - leaf.reservedBytes() - leaf.aggregateHeadroomBytes());
    const uint64_t limit = leaf.ingressPoolLimitBytes();
    leaf.registerIngressPort(1);
    leaf.registerEgressPort(1);
    assert(leaf.ingressPoolLimitBytes() == limit);
    // Synthetic/background ingress objects are logical producers attached to
    // existing ports.  Registering them must not consume another physical
    // port's reserved cells or headroom.
    for (uint32_t port = 13; port <= 140; ++port) {
        leaf.registerIngressPort(port);
        leaf.registerEgressPort(port);
    }
    assert(leaf.ingressPortCount() == 12);
    assert(leaf.egressPortCount() == 12);
    assert(leaf.ingressPoolLimitBytes() == limit);

    BroadcomMmu spine(buffer, 1048, 0.125, 1.0, headroom, 4096);
    spine.configurePhysicalPorts(16, 16);
    assert(spine.ingressPoolLimitBytes() < leaf.ingressPoolLimitBytes());
}

static void test_resume_has_eight_mtu_hysteresis() {
    BroadcomMmu mmu(9ULL * 1024 * 1024, 1048, 0.125, 1.0,
                    108288, 4096);
    mmu.configurePhysicalPorts(16, 16);
    mmu.registerIngressPort(1);
    mmu.registerEgressPort(1);
    while (!mmu.shouldPause(1, 3))
        assert(mmu.admit(1, 3, 1, 3, 4096) == BroadcomMmu::ADMIT);
    const uint64_t xoff = mmu.ingressPgBytes(1, 3);
    assert(!mmu.shouldResume(1, 3));
    while (xoff - mmu.ingressPgBytes(1, 3) < 7 * 4096)
        mmu.release(1, 3, 1, 3, 4096);
    assert(!mmu.shouldResume(1, 3));
    mmu.release(1, 3, 1, 3, 4096);
    assert(mmu.shouldResume(1, 3));
}

static void test_resume_gap_is_configurable() {
    BroadcomMmu gap16(9ULL * 1024 * 1024, 1048, 0.125, 1.0,
                      108288, 4096, 16 * 1024);
    BroadcomMmu gap64(9ULL * 1024 * 1024, 1048, 0.125, 1.0,
                      108288, 4096, 64 * 1024);
    assert(gap16.xonGapBytes() == 16 * 1024);
    assert(gap64.xonGapBytes() == 64 * 1024);
}

int main() {
    test_egress_guarantee_and_dynamic_threshold();
    test_pg_pause_resume_and_headroom();
    test_ports_and_service_pools_are_independent();
    test_ingress_sp_accounting_is_symmetric();
    test_dcqcn_wred_curve_uses_pmax();
    test_physical_ports_fix_pool_limits_before_traffic();
    test_resume_has_eight_mtu_hysteresis();
    test_resume_gap_is_configurable();
    return 0;
}
