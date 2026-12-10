"""Build a study-local extension of the hash-verified two-level simulator."""

import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
STUDY = Path(__file__).resolve().parent
P = STUDY.parents[1]
ROOT = P.parents[1]
RUN_ID = "derived-pause-alpha-20261207"
BUILD = P / ".build" / RUN_ID
RESULTS = P / "results" / RUN_ID
BINARY = BUILD / "simulate"
PREVIOUS = P / "results/collective-two-level-20261207"
ORIGINAL = P / "studies/collective_two_level"
BASE_BUILD = P / ".build" / PREVIOUS.name
MODEL = BUILD / "model"


def load_file(module_name, path):
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def change(source, old, new):
    if source.count(old) != 1:
        raise RuntimeError("generated adapter anchor count changed: " + old)
    return source.replace(old, new)


def checked_manifest():
    verifier = load_file("two_level_verify_build", PREVIOUS / "verify.py")
    _, binary_hash = verifier.matrix_inputs()
    record = json.loads((PREVIOUS / "VERIFICATION.json").read_text())
    for key, name in (("verifier", "verify.py"), ("build", "BUILD.json"),
                      ("plan", "plan.json"), ("results", "RESULTS.csv"), ("paired", "PAIRED.csv")):
        if record[key + "_sha256"] != sha(PREVIOUS / name):
            raise RuntimeError("original verified artifact changed: " + name)
    if not record["passed"] or record["binary_sha256"] != binary_hash or record["runs"] != 40:
        raise RuntimeError("incomplete original physical verification")
    return record


def prepare():
    upstream = checked_manifest()
    prepare_model = load_file("two_level_prepare", P / "astra_rdma/prepare_model.py")
    prepare_model.prepare(P / "src", MODEL)
    # The original study's sampling, gate and admission insertion points are
    # already part of its recorded generated main.cpp. Verify the WHOLE model
    # against that original build before adding the derived-policy branches.
    for name in ("main.cpp", "model_hooks.inc"):
        shutil.copy2(BASE_BUILD / "model" / name, MODEL / name)
    verified_files = {}
    for old in sorted((BASE_BUILD / "model").rglob("*")):
        if old.is_file():
            name = old.relative_to(BASE_BUILD / "model")
            digest = sha(old)
            if sha(MODEL / name) != digest:
                raise RuntimeError("baseline-generated model differs at " + str(name))
            verified_files[str(name)] = digest
    if {str(p.relative_to(MODEL)) for p in MODEL.rglob("*") if p.is_file()} != set(verified_files):
        raise RuntimeError("unexpected model files in isolated build")

    main = MODEL / "main.cpp"
    source = '#include "formula.h"\n' + main.read_text()
    source = change(source, '#include "gate_event.inc"', '''if (collective_policy == "derived") {
#include "derived_gate.inc"
   } else {
#include "gate_event.inc"
   }''')
    legacy_threshold = ("active_threshold=(mmu_shared_capacity(owner)-mmu_shared_used(owner))/"
                        "trim_observed.at(port).pause_alpha_divisor;")
    source = change(source, legacy_threshold, '''if (collective_policy == "derived") {
    const auto& state = trim_observed.at(port);
    active_threshold = derived_alpha::threshold(mmu_shared_capacity(owner) - mmu_shared_used(owner),
                                                state.derived_numerator, state.derived_denominator);
   } else {
    ''' + legacy_threshold + '''
   }''')
    source = change(source, '#include "admission_event.inc"', '''if (collective_policy == "derived") {
#include "derived_admission.inc"
  } else {
#include "admission_event.inc"
  }''')
    action = 'p->wire=HEADER_WIRE;note_trim(p);LIGHT_TRACE("trim",'
    source = change(source, action, '''p->wire=HEADER_WIRE;note_trim(p);
   if (collective_policy == "derived") {
#include "derived_trim.inc"
   }
   LIGHT_TRACE("trim",''')
    main.write_text(source)

    state = MODEL / "trim_execution.h"
    state.write_text(change(state.read_text(), "unsigned pause_alpha_divisor=0;",
                            "unsigned pause_alpha_divisor=0;\n unsigned derived_numerator=0, derived_denominator=1;"))
    backend = BUILD / "backend.cpp"
    shutil.copy2(BASE_BUILD / "backend.cpp", backend)
    driver = BUILD / "driver.cpp"
    driver_source = (ORIGINAL / "driver.cpp").read_text()
    driver_source = change(driver_source, 'off|f32|f16|adaptive', 'off|f32|f16|adaptive|derived')
    driver.write_text(change(driver_source, '{"off","f32","f16","adaptive"}',
                             '{"off","f32","f16","adaptive","derived"}'))
    return upstream, verified_files


def build():
    upstream, common_model = prepare()
    includes = ["-I" + str(path) for path in (STUDY, ORIGINAL, BUILD, P / "astra_rdma",
                                                P / "studies/snapshot_beta", ROOT / "sim")]
    lib = ROOT / "sim/libhtsim.a"
    compiler = ["g++", "-std=c++17", "-O2", *includes]
    subprocess.run([*compiler, "-c", BUILD / "backend.cpp", "-o", BUILD / "backend.o"], check=True)
    subprocess.run([*compiler, BUILD / "driver.cpp", BUILD / "backend.o", lib, "-o", BINARY], check=True)
    inputs = [STUDY / "build.py", STUDY / "formula.h", *sorted(STUDY.glob("derived_*.inc")),
              ORIGINAL / "driver.cpp", ORIGINAL / "workloads.h", ORIGINAL / "waterline.h",
              *sorted(ORIGINAL.glob("*.inc")), BUILD / "driver.cpp", BUILD / "backend.cpp",
              *sorted(p for p in MODEL.rglob("*") if p.is_file()), lib, PREVIOUS / "BUILD.json"]
    record = dict(binary_sha256=sha(BINARY), compiler=subprocess.check_output(
        ["g++", "--version"], text=True).splitlines()[0],
        inputs={str(p.relative_to(ROOT)): sha(p) for p in inputs},
        previous_binary_sha256=upstream["binary_sha256"],
        previous_verification_sha256=sha(PREVIOUS / "VERIFICATION.json"),
        baseline_model_files_before_policy_changes=common_model,
        modified_model_files=["main.cpp", "trim_execution.h"],
        shared_backend_sha256=sha(BUILD / "backend.cpp"))
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "BUILD.json").write_text(json.dumps(record, indent=2) + "\n")
    print("Built", BINARY, record["binary_sha256"], flush=True)


if __name__ == "__main__":
    build()
