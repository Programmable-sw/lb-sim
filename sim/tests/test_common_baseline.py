#!/usr/bin/env python3
import importlib.util
import hashlib
import sys
import tempfile
import threading
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "experiments/n-mrc/run_common_baseline.py"


def main():
    spec = importlib.util.spec_from_file_location("common_baseline", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    common = module.common_profile()
    assert common["nodes"] == 128
    assert common["paths"] == 8
    assert common["linkspeed"] == 400000
    assert common["mtu"] == 4096
    assert common["hop_latency"] == 0.5
    assert common["switch_latency"] == 0.5
    assert common["buffer_preset"] == "20mib"
    assert common["shared_buffer_mb"] == 20
    defaults = module.estimate_tier_limits(
        module.buffer_profile(), (24, 8), 400000, 0.5, 4096)
    assert defaults[0]["headroom_per_port"] == 58288
    assert common["shared_ingress_alpha"] == 0.125
    assert module.buffer_profile("40mib")["shared_buffer_mb"] == 40
    assert module.ecn_profile("dcqcn") == {
        "name": "conservative", "kmin": 100 * 1024,
        "kmax": 400 * 1024, "pmax": 0.20}
    assert module.ecn_profile("dcqcn", "balanced") == {
        "name": "balanced", "kmin": 256 * 1024,
        "kmax": 768 * 1024, "pmax": 0.20}
    assert module.ecn_profile("dctcp_variant") == {
        "name": "calibrated_400g", "kmin": 100 * 1024,
        "kmax": 400 * 1024, "pmax": 0.2}
    assert common["seeds"] == (13, 29, 47)
    assert common["queue_model"] == "shared"
    small = module.common_profile(nodes=16, paths=4, queue_model="trim")
    assert small["nodes"] == 16
    assert small["paths"] == 4
    assert small["queue_model"] == "trim"
    profiles = module.lb_profiles()
    assert profiles["ecmp"]["cc"] == "dcqcn"
    assert profiles["ecmp"]["rx"] == "gbn"
    assert profiles["conga"]["cc"] == "dcqcn"
    assert profiles["conga"]["rx"] == "gbn"
    assert profiles["mprdma"]["cc"] == "dctcp_variant"
    assert profiles["reps"]["cc"] == "dctcp_variant"
    assert profiles["mrc"] == {"lb": "mrc", "cc": "nscc", "rx": "sp"}
    assert module.ecn_profile("nscc") == {
        "name": "calibrated_400g", "kmin": 100 * 1024,
        "kmax": 400 * 1024, "pmax": 0.2}
    mrc_cmd = module.command("htsim_roce", "traffic.tm", "out.dat",
                             small, profiles["mrc"], 13)
    assert mrc_cmd[mrc_cmd.index("-paths") + 1] == "4"
    assert profiles["glb"]["cc"] == "dctcp_variant"
    assert profiles["glb"]["granularity"] == "packet"
    assert profiles["glb"]["topk"] == 4
    assert profiles["glb"]["factors"] == (0.5, 0.0, 0.5, 0.0, 0.0)
    assert profiles["avail"]["cc"] == "dctcp_variant"
    assert profiles["grade"]["cc"] == "dctcp_variant"
    assert profiles["netaware"]["cc"] == "dctcp_variant"
    assert profiles["ops"]["cc"] == "dctcp_variant"
    shared_cmd = module.command("htsim_roce", "traffic.tm", "out.dat",
                                common, profiles["glb"], 13)
    assert "-stop_when_flows_complete" in shared_cmd
    assert shared_cmd[shared_cmd.index("-progress_interval_us") + 1] == "100"
    assert shared_cmd[shared_cmd.index("-roce_rto_us") + 1] == "200"
    assert shared_cmd[shared_cmd.index("-queue_type") + 1] == "shared_buffer_ecn"
    assert shared_cmd[shared_cmd.index("-pfc") + 1] == "on"
    ecn_index = shared_cmd.index("-lossless_ecn_bytes")
    assert shared_cmd[ecn_index + 1:ecn_index + 3] == ["102400", "409600"]
    assert shared_cmd[shared_cmd.index("-lossless_ecn_pmax") + 1] == "0.2"
    assert shared_cmd[shared_cmd.index("-nodes") + 1] == "128"
    assert shared_cmd[shared_cmd.index("-glb_topk") + 1] == "4"
    factor_index = shared_cmd.index("-glb_factors")
    assert shared_cmd[factor_index + 1:factor_index + 6] == [
        "0.5", "0.0", "0.5", "0.0", "0.0"]
    trim_cmd = module.command("htsim_roce", "traffic.tm", "out.dat",
                              small, profiles["glb"], 13)
    assert trim_cmd[trim_cmd.index("-queue_type") + 1] == "composite_ecn_lb"
    assert trim_cmd[trim_cmd.index("-pfc") + 1] == "off"
    assert trim_cmd[trim_cmd.index("-roce_rto_us") + 1] == "70"
    assert "-shared_buffer_mb" not in trim_cmd
    assert module.queue_capabilities(common) == {
        "pfc": True, "shared_buffer": True, "trimming": False}
    assert module.queue_capabilities(small) == {
        "pfc": False, "shared_buffer": False, "trimming": True}
    shared_trim = module.common_profile(pfc="off", trim_threshold_bytes=512 * 1024)
    shared_trim_cmd = module.command(
        "htsim_roce", "traffic.tm", "out.dat", shared_trim,
        profiles["mprdma"], 13)
    assert shared_trim_cmd[shared_trim_cmd.index("-queue_type") + 1] == \
        "shared_buffer_ecn"
    assert shared_trim_cmd[shared_trim_cmd.index("-pfc") + 1] == "off"
    assert shared_trim_cmd[shared_trim_cmd.index("-roce_rto_us") + 1] == "70"
    assert shared_trim_cmd[shared_trim_cmd.index("-shared_trim_bytes") + 1] == \
        str(512 * 1024)
    assert module.queue_capabilities(shared_trim) == {
        "pfc": False, "shared_buffer": True, "trimming": True}
    pfc_and_trim = module.common_profile(pfc="on", trim_threshold_bytes=384 * 1024)
    assert module.queue_capabilities(pfc_and_trim) == {
        "pfc": True, "shared_buffer": True, "trimming": True}
    flowlet_profiles = module.lb_profiles("flowlet")
    flowlet_profile = flowlet_profiles["glb"]
    assert flowlet_profile["cc"] == "dcqcn"
    flowlet_cmd = module.command("htsim_roce", "traffic.tm", "out.dat",
                                 common, flowlet_profile, 13)
    assert flowlet_cmd[flowlet_cmd.index("-ar_granularity") + 1] == "flowlet"
    assert flowlet_cmd[flowlet_cmd.index("-roce_rx_mode") + 1] == "gbn"
    topo_common = module.common_profile(nodes=128, paths=64,
                                        topology="os2.topo")
    topo_cmd = module.command("htsim_roce", "traffic.tm", "out.dat",
                              topo_common, profiles["ecmp"], 13)
    assert topo_cmd[topo_cmd.index("-roce_rto_us") + 1] == "200"
    assert topo_cmd[topo_cmd.index("-topo") + 1] == "os2.topo"
    dctcp_cmd = module.command("htsim_roce", "traffic.tm", "out.dat",
                               common, profiles["reps"], 13)
    assert dctcp_cmd[dctcp_cmd.index("-roce_rto_us") + 1] == "200"
    dctcp_ecn = dctcp_cmd.index("-lossless_ecn_bytes")
    assert dctcp_cmd[dctcp_ecn + 1:dctcp_ecn + 3] == ["102400", "409600"]
    assert dctcp_cmd[dctcp_cmd.index("-lossless_ecn_pmax") + 1] == "0.2"
    assert shared_cmd[ecn_index + 1:ecn_index + 3] == \
        dctcp_cmd[dctcp_ecn + 1:dctcp_ecn + 3]
    tier_limits = module.estimate_tier_limits(
        module.buffer_profile("9mib"), (12, 16), 400000, 1.0, 4096)
    module.validate_ecn_profile(module.ecn_profile("dcqcn"), tier_limits, 4096)
    try:
        module.validate_ecn_profile(
            module.ecn_profile("dcqcn", "broad"), tier_limits, 4096)
    except ValueError as error:
        assert "Kmax" in str(error)
    else:
        raise AssertionError("broad DCQCN profile must be rejected for 9 MiB")
    metrics = module.run_metrics(
        "Flow Roce_0_1 7 finished at 12.5 total bytes 4096 bg traffic 0 flowid 7\n"
        "Flow Roce_1_2 8 finished at 20 total bytes 8192 bg traffic 0 flowid 8\n"
        "New: 20 Rtx: 3\n"
        "RoceDiag acks=10 nacks=2 nacks_ooo=1 nacks_loss=1 rtos=0 "
        "ooo_received_packets=3 ooo_duplicate_packets=1 ooo_bitmap_overflows=0 "
        "ecn_echo_acks=2 nacks_trim=2\n"
        "BoundedRecoveryDiag exact_trim_recoveries=2 sack_loss_recoveries=3\n"
        "PathSelectDiag topology_path_combo=64\n"
        "QueueDiag lossless_overflows=0 composite_trims=4 composite_drops=0 "
        "composite_ecn_marks=5 lossless_ecn_marks=7 first_lossless_ecn_ps=100\n"
        "SharedBufferDiag total_bytes=1 peak_bytes=9 headroom_bytes=11 "
        "overflows=0 pfc_pause=2 pfc_resume=2 pfc_active=1 "
        "pfc_peak_active=4 pfc_paused_time_ps=25000000 first_pfc_pause_ps=200 "
        "min_pause_threshold_bytes=13\n",
        {7: 2.5, 8: 5.0})
    assert abs(metrics["ooo_per_ack"] - 0.3) < 1e-12
    assert metrics["composite_trims"] == 4
    assert metrics["pfc_pause"] == 2
    assert metrics["pfc_active"] == 1
    assert metrics["pfc_peak_active"] == 4
    assert metrics["lossless_ecn_marks"] == 7
    assert metrics["nacks_trim"] == 2
    assert metrics["exact_trim_recoveries"] == 2
    assert metrics["sack_loss_recoveries"] == 3
    assert metrics["shared_headroom_bytes"] == 11
    assert metrics["min_pause_threshold_bytes"] == 13
    assert metrics["topology_path_combo"] == 64
    assert metrics["completed_flows"] == 2
    assert metrics["completion_time_us"] == 20.0
    assert metrics["mean_finish_us"] == 16.25
    assert metrics["p95_finish_us"] == 20.0
    assert metrics["p99_finish_us"] == 20.0
    assert metrics["mean_fct_us"] == 12.5
    assert metrics["p95_fct_us"] == 15.0
    assert metrics["p99_fct_us"] == 15.0
    assert metrics["pfc_paused_time_us"] == 25.0
    assert metrics["first_lossless_ecn_ps"] == 100
    assert metrics["first_pfc_pause_ps"] == 200
    assert metrics["new_packets"] == 20
    assert metrics["retransmissions"] == 3
    assert module.completion_ok(metrics, 2)
    assert not module.completion_ok(metrics, 3)
    assert module.traffic_connection_count("Nodes 128\nConnections 42\n") == 42
    assert module.traffic_node_count("Nodes 128\nConnections 42\n") == 128
    assert module.traffic_start_times(
        "Nodes 2\nConnections 2\n"
        "0->1 id 7 start 2500000 size 4096\n"
        "1->0 id 8 start 5000000 size 4096\n") == {7: 2.5, 8: 5.0}
    bounded = module.common_profile(end_time_us=10000)
    bounded_cmd = module.command("htsim_roce", "traffic.tm", "out.dat",
                                 bounded, profiles["ecmp"], 13)
    assert bounded_cmd[bounded_cmd.index("-end") + 1] == "10000"
    payload = b"Nodes 16\nConnections 0\n"
    assert module.sha256_bytes(payload) == hashlib.sha256(payload).hexdigest()

    with tempfile.TemporaryDirectory() as directory:
        log_path = Path(directory) / "partial.log"
        result = {}

        def run_child():
            result["returncode"] = module.run_streamed([
                sys.executable, "-c",
                "import sys,time; print('started', flush=True); "
                "time.sleep(0.25); print('failed', flush=True); sys.exit(7)",
            ], log_path)

        thread = threading.Thread(target=run_child)
        thread.start()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if log_path.exists() and "started" in log_path.read_text():
                break
            time.sleep(0.01)
        else:
            raise AssertionError("child output was not durable before child exit")
        assert thread.is_alive()
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert result["returncode"] == 7
        assert log_path.read_text() == "started\nfailed\n"


if __name__ == "__main__":
    main()
