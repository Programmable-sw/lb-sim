"""Run the frozen study; each complete point is retained with its executable digest."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import time

from build import RESULTS, BINARY, sha

def plan():
    pts = []
    for seed in (73,101):
        for profile in ("full100","pulse100","healthy"):
            policies = ("off","f32","f16","adaptive") if profile!="healthy" else ("off","adaptive")
            for work in ("a2a","allgather"):
                pts.extend(dict(work=work,seed=seed,profile=profile,policy=p) for p in policies)
    return dict(workloads=["a2a","allgather"],seeds=[73,101],
                fault_start_us=50,pulse_duration_us=200,slow_gbps=100,healthy_gbps=400,
                guard_bytes=196608,poll_us=1,read_us=1,points=pts)

def run(point, fingerprint):
    w,s,z,p = (point[k] for k in ("work","seed","profile","policy"))
    folder = RESULTS/"runs"/f"{w}__s{s}__{z}__{p}"
    folder.mkdir(parents=True,exist_ok=True)
    status = folder/"status.json"
    final = folder/"events.jsonl.gz"
    if status.exists():
        old=json.loads(status.read_text())
        if old["exit_code"]==0:
            if final.is_file() and old["binary_sha256"]==fingerprint and old["events_sha256"]==sha(final):
                return
            raise RuntimeError(f"completed result has a different build or damaged trace: {folder}")
    temporary=folder/"events.jsonl.gz.partial"
    cmd=[str(BINARY),w,p,str(s),z]
    start=time.monotonic()
    with (folder/"stderr.log").open("wb") as err, temporary.open("wb") as data:
        process=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=err)
        compressor=subprocess.Popen(["gzip","-1","-c"],stdin=process.stdout,stdout=data)
        process.stdout.close()
        sim_rc=process.wait()
        zip_rc=compressor.wait()
    code=sim_rc or zip_rc
    record=dict(**point,workload=w,command=cmd,binary_sha256=fingerprint,exit_code=code,wall_s=time.monotonic()-start)
    if code==0:
        temporary.replace(final)
        record["events_sha256"]=sha(final)
    tmp_status=folder/"status.json.tmp"
    tmp_status.write_text(json.dumps(record,indent=2)+"\n")
    tmp_status.replace(status)
    print(folder.name,code,round(record["wall_s"],2),flush=True)
    if code: raise RuntimeError(f"simulation failed: {folder/'stderr.log'}")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--jobs",type=int,default=6)
    parser.add_argument("--plan-only",action="store_true")
    args=parser.parse_args()
    study=plan()
    RESULTS.mkdir(parents=True,exist_ok=True)
    record=RESULTS/"plan.json"
    if record.exists() and json.loads(record.read_text())!=study:
        raise RuntimeError("registered design differs from requested run")
    if not record.exists(): record.write_text(json.dumps(study,indent=2)+"\n")
    if args.plan_only: return
    fingerprint=sha(BINARY)
    if fingerprint!=json.loads((RESULTS/"BUILD.json").read_text())["binary_sha256"]:
        raise RuntimeError("executable differs from manifest")
    with ThreadPoolExecutor(max_workers=max(1,args.jobs)) as pool:
        list(pool.map(lambda point:run(point,fingerprint),study["points"]))

if __name__=="__main__":
    main()
