"""Small stress fixture: opt-in observation must not change protocol events."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
from test_mrc_glb_protocol_smoke import BINARY, TOPOLOGY

def metrics(text):
    tags = ("ProgressDiag ", "RoceDiag ", "SharedBufferDiag ", "PaperGlbDiag ")
    return [line for line in text.splitlines()
            if line.startswith(tags) or re.match(r"^\.*Flow .* finished at ", line)]

def main():
    with tempfile.TemporaryDirectory(prefix="htsim-audit-neutrality-") as tmp:
        d=Path(tmp); (d/"test.topo").write_text(TOPOLOGY)
        flows=[f"{src}->8 id {1+src*8+i} start 0 size 528416"
               for src in range(8) for i in range(8)]
        flows.append("9->0 id 65 start 100000000 size 65536 lb ecmp cc dcqcn")
        (d/"test.cm").write_text("Nodes 16\nConnections 65\n"+"\n".join(flows)+"\n")
        for weights in (("0.5","0","0.5","0","0"),("0.35","0.1","0.35","0.1","0.1")):
            outputs=[]
            for enabled in (False, True):
                cmd=[str(BINARY),"-o",str(d/"test.dat"),"-tm",str(d/"test.cm"),
                     "-topo",str(d/"test.topo"),"-nodes","16","-tiers","2","-paths","8",
                     "-linkspeed","400000","-mtu","4096","-hop_latency","0.5",
                     "-switch_latency","0.5","-lb","glb","-cc","dctcp_variant",
                     "-roce_rx_mode","sp","-queue_type","shared_buffer_ecn",
                     "-shared_buffer_mb","20","-lossless_ecn_bytes","102400","409600",
                     "-lossless_ecn_pmax","0.2","-pfc","on","-end","10000",
                     "-seed","13","-ar_granularity","packet","-glb_topk","4",
                     "-glb_factors",*weights,"-glb_update_us","1","-glb_gcn_update_us","15",
                     "-stop_when_flows_complete"]
                env=dict(os.environ);env["HTSIM_FABRIC_AUDIT"]="1" if enabled else "0"
                result=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=90)
                assert result.returncode==0,result.stderr
                assert len(re.findall(r"finished at .* flowid \d+",result.stdout))==65
                outputs.append(result.stdout)
            assert metrics(outputs[0])==metrics(outputs[1]),"observers changed protocol outcomes/events"
            assert "AuditPfc " not in outputs[0] and "GLB_AUDIT_PATH " not in outputs[0]
            on=outputs[1]
            pfc=re.search(r"pfc_pause=(\d+)",on)
            episodes=sum(int(v) for v in re.findall(r"^AuditPfc .* episodes=(\d+)",on,re.M))
            assert episodes==int(pfc[1]),(episodes,pfc[1])
            assert "GLB_AUDIT_PATH " in on and "AuditPort " in on
            print("PASS audit neutrality weights="+"/".join(weights),
                  "qps=65/65 identical_events=1 pfc_episodes="+str(episodes))

if __name__=="__main__":main()
