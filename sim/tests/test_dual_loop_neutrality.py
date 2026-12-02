"""Tiny actual CLI replay: old binary, new observer off/on preserve all decisions."""
import os,subprocess,tempfile
from pathlib import Path
from test_mrc_glb_protocol_smoke import TOPOLOGY,BINARY
from test_egress_audit_neutrality import metrics
def main():
    old=Path('/tmp/htsim_roce_pre_dual_loop_e367dd24')
    with tempfile.TemporaryDirectory(prefix='dual-loop-neutral-') as tmp:
        d=Path(tmp);(d/'topo').write_text(TOPOLOGY)
        (d/'cm').write_text('Nodes 16\nConnections 3\n0->8 id 1 start 0 size 532480\n1->9 id 2 start 0 size 532480\n2->10 id 101 start 10000000 size 65536 lb ecmp cc dcqcn ecmp_entropy 3\n')
        args=['-o',str(d/'out'),'-tm',str(d/'cm'),'-topo',str(d/'topo'),'-nodes','16','-tiers','2','-paths','8',
              '-linkspeed','400000','-mtu','4096','-lb','mrc-glb','-cc','nscc','-queue_type','shared_buffer_ecn',
              '-shared_buffer_mb','20','-lossless_ecn_bytes','102400','409600','-lossless_ecn_pmax','.2','-pfc','on',
              '-roce_rx_mode','sp','-seed','13','-end','2000','-ar_granularity','packet','-glb_topk','4',
              '-glb_factors','.35','.1','.35','.1','.1','-glb_update_us','1','-glb_gcn_update_us','15','-stop_when_all_flows_complete']
        env={k:v for k,v in os.environ.items() if not k.startswith('HTSIM_')}
        env.update(HTSIM_CONFLICT_TRACE_FLOWS='1,2,101',HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_PORT_AUDIT='1',HTSIM_A2A_QA_AGGREGATE='1')
        for mode in ('H-shadow','HG'):
            results=[]
            for binary,on in ((old,'0'),(BINARY,'0'),(BINARY,'1')):
                p=subprocess.run([str(binary)]+args+['-mrc_glb_experiment',mode],env=dict(env,HTSIM_DUAL_LOOP_AUDIT=on),capture_output=True,text=True,timeout=30)
                assert p.returncode==0,p.stderr
                decisions=[l for l in p.stdout.splitlines() if l.startswith(('ConflictRoute ','ConflictSend ','ConflictEvState ','ConflictWaitTransition '))]
                results.append((metrics(p.stdout),decisions))
                if on=='1':assert 'DualService ' in p.stdout and ' fast_before=' in p.stdout
                else:assert 'DualService ' not in p.stdout
            assert results[0]==results[1]==results[2],f'{mode} diagnostic changed protocol trace'
    print('PASS old/new binary and observer off/on identical metrics, sends, EVs, actual routes, wait transitions')
if __name__=='__main__':main()
