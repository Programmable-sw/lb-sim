#!/usr/bin/env python3
import importlib.util
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "experiments/n-mrc/run_glb_pfc_collective.py"
spec = importlib.util.spec_from_file_location("runner", RUNNER)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def test_plan_contract():
    with tempfile.TemporaryDirectory() as directory:
        cells = runner.plan(Path(directory))
    assert len(cells) == 2 * 3 * 3 * 4
    groups = {}
    for cell in cells:
        key = (cell["temperature"], cell["load"], cell["seed"])
        groups.setdefault(key, []).append(cell)
        command = cell["command"]
        for required in ("sp", "shared_buffer_ecn", "on", "packet", "1", "15"):
            assert required in command
    for group in groups.values():
        assert len({cell["traffic_sha256"] for cell in group}) == 1
        assert {cell["mode"] for cell in group} == set(runner.MODES)
    for cell in cells:
        lb, cc = runner.MODES[cell["mode"]]
        assert cell["command"][cell["command"].index("-lb") + 1] == lb
        assert cell["command"][cell["command"].index("-cc") + 1] == cc
        buffer_index = cell["command"].index("-shared_buffer_mb")
        assert cell["command"][buffer_index + 1] == "20"
        ecn_index = cell["command"].index("-lossless_ecn_bytes")
        assert cell["command"][ecn_index + 1:ecn_index + 3] == [
            "98304", "393216"]

    custom = runner.plan(Path(directory), seeds=(13,), shared_buffer_mb=20,
                         ecn_kmin_bytes=96 * 1024,
                         ecn_kmax_bytes=384 * 1024)
    for cell in custom:
        ecn_index = cell["command"].index("-lossless_ecn_bytes")
        assert cell["command"][ecn_index + 1:ecn_index + 3] == [
            "98304", "393216"]


if __name__ == "__main__":
    test_plan_contract()
