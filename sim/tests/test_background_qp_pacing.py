"""Existing25G QP cap must pace real packets while physical ports stay400G."""
import os,subprocess,tempfile
from pathlib import Path
from test_mrc_glb_protocol_smoke import BINARY,TOPOLOGY
from test_mrc_glb_conflict_cli import rows

def main():
    with tempfile.TemporaryDirectory(prefix='qp-pacing-') as tmp:
        d=Path(tmp);(d/'topo').write_text(TOPOLOGY)
        (d/'input').write_text('Nodes 16\nConnections 1\n0->8 id 101 start 0 size 245760 lb ecmp cc dcqcn ecmp_entropy 0 rate_mbps 25000\n')
        env={k:v for k,v in os.environ.items() if not k.startswith('HTSIM_')}
        env.update(HTSIM_CONFLICT_TRACE_FLOWS='101',HTSIM_FABRIC_AUDIT='1',HTSIM_A2A_QA_AGGREGATE='1')
        c=[str(BINARY),'-o',str(d/'out'),'-tm',str(d/'input'),'-topo',str(d/'topo'),'-nodes','16','-tiers','2','-paths','8',
            '-linkspeed','400000','-mtu','4096','-hop_latency','.5','-switch_latency','.5','-lb','mrc-glb','-cc','nscc',
            '-mrc_glb_experiment','H','-roce_rx_mode','sp','-queue_type','shared_buffer_ecn','-shared_buffer_mb','20',
            '-lossless_ecn_bytes','102400','409600','-lossless_ecn_pmax','.2','-pfc','on','-end','1000','-seed','13','-stop_when_all_flows_complete']
        p=subprocess.run(c,env=env,capture_output=True,text=True,timeout=30)
        assert p.returncode==0,p.stdout[-1000:]+p.stderr
        sends=rows(p.stdout,'ConflictSend');assert len(sends)==60
        ts=[int(s['ts_ps']) for s in sends];expected=4160*8*10**12//25000000000
        assert all(b-a==expected for a,b in zip(ts,ts[1:])),ts
        assert all(int(l['bitrate'])==400000000000 for l in rows(p.stdout,'ConflictLink'))
        assert 'rate_mbps 25000' in p.stdout and len(rows(p.stdout,'A2aFlow'))==1
        print(f'PASS60real packets,QP25Gbps spacing={expected}ps,source span={(ts[-1]-ts[0])/1e6:.5f}us,physical ports400G')

if __name__=='__main__':main()
