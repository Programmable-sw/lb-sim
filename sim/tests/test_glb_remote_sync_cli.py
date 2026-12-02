"""Actual CLI gate: default15/30 replay, explicit lease, passive sync observer."""
import os, subprocess, tempfile
from pathlib import Path
from test_mrc_glb_protocol_smoke import BINARY, TOPOLOGY
from test_egress_audit_neutrality import metrics


def main():
    with tempfile.TemporaryDirectory(prefix='glb-sync-') as tmp:
        d=Path(tmp);(d/'topo').write_text(TOPOLOGY)
        (d/'cm').write_text('Nodes 16\nConnections 3\n0->8 id 1 start 0 size 532480\n1->9 id 2 start 0 size 532480\n2->10 id 101 start 10000000 size 65536 lb ecmp cc dcqcn ecmp_entropy 3\n')
        args=['-o',str(d/'out'),'-tm',str(d/'cm'),'-topo',str(d/'topo'),'-nodes','16','-tiers','2','-paths','8',
            '-linkspeed','400000','-mtu','4096','-lb','mrc-glb','-cc','nscc','-queue_type','shared_buffer_ecn',
            '-shared_buffer_mb','20','-lossless_ecn_bytes','102400','409600','-lossless_ecn_pmax','.2','-pfc','on',
            '-roce_rx_mode','sp','-seed','13','-end','2000','-ar_granularity','packet','-glb_topk','4',
            '-glb_factors','.35','.1','.35','.1','.1','-glb_update_us','1','-stop_when_all_flows_complete']
        env={k:v for k,v in os.environ.items() if not k.startswith('HTSIM_')}
        env.update(HTSIM_CONFLICT_TRACE_FLOWS='1,2,101',HTSIM_FABRIC_AUDIT='1',HTSIM_A2A_QA_AGGREGATE='1')
        for mode in ('H-shadow','HG'):
            old=subprocess.run([str(BINARY)]+args+['-mrc_glb_experiment',mode],env=env,capture_output=True,text=True)
            for interval,lease in ((15,30),(100,120)):
                outputs=[]
                for on in ('0','1'):
                    p=subprocess.run([str(BINARY)]+args+['-mrc_glb_experiment',mode,'-glb_gcn_update_us',str(interval),
                        '-glb_remote_lease_us',str(lease)],env=dict(env,HTSIM_DUAL_LOOP_AUDIT=on,HTSIM_GLB_SYNC_AUDIT=on),capture_output=True,text=True)
                    assert p.returncode==0,p.stdout[-500:]+p.stderr
                    assert f'gcn_min_ps={interval*1000000}' in p.stdout and f'remote_lease_ps={lease*1000000}' in p.stdout
                    assert 'lease_clock=generated_at' in p.stdout and 'util_window_ps=30000000' in p.stdout
                    decisions=[l.split(' fast_before=')[0] for l in p.stdout.splitlines() if l.startswith(('ConflictRoute ','ConflictSend ','ConflictNscc ','ConflictEvState ','ConflictWaitTransition '))]
                    outputs.append((metrics(p.stdout),decisions))
                    if on=='1':assert ' wire_q=' in p.stdout
                assert outputs[0]==outputs[1],'sync diagnostics changed protocol'
                if interval==15:
                    ds=[l for l in old.stdout.splitlines() if l.startswith(('ConflictRoute ','ConflictSend ','ConflictEvState ','ConflictWaitTransition '))]
                    assert ds==[l for l in outputs[0][1] if not l.startswith('ConflictNscc ')]
        print('PASS actual15/30 baseline,100/120 configuration, lease clock, utilization window, off/on protocol neutrality')


if __name__=='__main__':main()
