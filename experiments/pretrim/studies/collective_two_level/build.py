"""Build the two-level study against this checkout's 64-NIC transport and MMU."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

STUDY = Path(__file__).resolve().parent
P = STUDY.parents[1]
SIM = P.parents[1] / "sim"
ADAPTER = P / "astra_rdma"
BUILD = P / ".build/collective-two-level-20261207"
RESULTS = P / "results/collective-two-level-20261207"
MODEL = BUILD / "model"
BINARY = BUILD / "simulate"
INCLUDES = ["-I"+str(p) for p in (STUDY, BUILD, ADAPTER, P/"studies/snapshot_beta", SIM)]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def replace_once(src, before, after):
    if src.count(before) != 1:
        raise RuntimeError(f"unexpected number of source anchors: {before}")
    return src.replace(before, after)

def compile_backend():
    subprocess.run([sys.executable, ADAPTER/"prepare_model.py", P/"src", MODEL], check=True)
    shutil.copy2(ADAPTER/"model_hooks.inc", MODEL/"model_hooks.inc")
    main = MODEL/"main.cpp"
    s = '#include "waterline.h"\n#include <tuple>\n#include <string>\nextern std::string collective_policy;\n' + main.read_text()
    start = s.index("   pretrim::PauseAlpha selection{0,false};")
    end = s.index("\n  }",start)
    s = s[:start] + '#include "gate_event.inc"' + s[end:]
    old = " void observe_trim_pause(const string& port,bool sampled_pause,simtime_picosec sampled_at){"
    s = replace_once(s, old, '#include "observe.inc"\n'+old.replace("sampled_at){","sampled_at,uint64_t sampled_q=0){"))
    s = replace_once(s, "vector<pair<string,bool>> sampled;", "vector<tuple<string,bool,uint64_t>> sampled;")
    s = replace_once(s, "sampled.push_back(make_pair(port,data_port_paused[port]));",
        """const auto queue = special_q(port);
   const bool paused = data_port_paused[port];
   sampled.emplace_back(port,paused,queue);
   if (pause_alpha) study_capture(port,paused,queue,batch.at("leaf"+to_string(leaf)));""")
    s = replace_once(s, "observe_trim_pause(item.first,item.second,sampled_at);",
                     "observe_trim_pause(get<0>(item),get<1>(item),sampled_at,get<2>(item));")
    anchor = "  if(generic_trim && (pretrim::uses_snapshot_beta"
    s = replace_once(s, anchor, '#include "admission_event.inc"\n'+anchor)
    main.write_text(s)
    backend = BUILD/"backend.cpp"
    source = (ADAPTER/"backend.cpp").read_text()
    source = replace_once(source, 'if(c.seed!=41 && c.seed!=42)throw std::runtime_error("supported experiment seeds are 41 and 42");',
                          'if(c.seed<=0)throw std::invalid_argument("seed must be positive");')
    backend.write_text(source)
    subprocess.run(["make","-s","-C",SIM,"libhtsim.a"],check=True)
    subprocess.run(["g++","-std=c++17","-O2",*INCLUDES,"-c",backend,"-o",BUILD/"backend.o"],check=True)

def link_driver():
    subprocess.run(["g++","-std=c++17","-O2",*INCLUDES,STUDY/"driver.cpp",BUILD/"backend.o",
                    SIM/"libhtsim.a","-o",BINARY],check=True)
    paths = [*sorted(STUDY.glob("*.h")),*sorted(STUDY.glob("*.inc")),STUDY/"driver.cpp",STUDY/"build.py",
             ADAPTER/"backend.cpp",ADAPTER/"backend.h",ADAPTER/"direct_schedule.h",ADAPTER/"prepare_model.py",
             P/"studies/snapshot_beta/pair_keys.h",MODEL/"main.cpp",MODEL/"model_hooks.inc",
             MODEL/"SOURCE_MANIFEST.json",BUILD/"backend.cpp",SIM/"libhtsim.a"]
    record = dict(binary_sha256=sha(BINARY),compiler=subprocess.check_output(["g++","--version"],text=True).splitlines()[0],
                  inputs={str(p.relative_to(P.parents[1])):sha(p) for p in paths})
    RESULTS.mkdir(parents=True,exist_ok=True)
    (RESULTS/"BUILD.json").write_text(json.dumps(record,indent=2)+"\n")

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--phase",choices=("all","backend","driver"),default="all")
    phase=parser.parse_args().phase
    if phase in ("all","backend"): compile_backend()
    if phase in ("all","driver"): link_driver()
