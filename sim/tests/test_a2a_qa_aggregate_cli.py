"""Small four-barrier chain plus late fixed background; never full A2A."""
import os
from pathlib import Path
import subprocess
import tempfile
from test_mrc_glb_protocol_smoke import BINARY,TOPOLOGY
from test_mrc_glb_conflict_cli import rows
from test_egress_audit_neutrality import metrics

def main():
    with tempfile.TemporaryDirectory(prefix='a2a-qa-aggregate-') as tmp:
        d=Path(tmp);(d/'topo').write_text(TOPOLOGY)
        lines=[]
        for r in range(4):
            for i in range(2):
                text=f'{i}->{8+i} id {r*2+i+1} '+('start 0' if not r else f'trigger {8+r}')+' size 528416'
                if r<3:text+=f' send_done_trigger {9+r}'
                lines.append(text)
        lines+=['2->10 id 65025 start 10000000000 size 65536 lb ecmp cc dcqcn']
        lines += [f'trigger id {t} barrier count 2' for t in (9,10,11)]
        (d/'cm').write_text('Nodes 16\nConnections 9\nTriggers 3\n'+'\n'.join(lines)+'\n')
        base=[str(BINARY),'-o',str(d/'log.dat'),'-tm',str(d/'cm'),'-topo',str(d/'topo'),
            '-nodes','16','-tiers','2','-paths','8','-linkspeed','400000','-mtu','4096',
            '-hop_latency','.5','-switch_latency','.5','-lb','mrc-glb','-cc','nscc','-queue_type','shared_buffer_ecn',
            '-shared_buffer_mb','20','-lossless_ecn_bytes','102400','409600','-lossless_ecn_pmax','.2','-pfc','on',
            '-roce_rx_mode','sp','-seed','13','-end','11000','-ar_granularity','packet','-glb_topk','4',
            '-glb_factors','.35','.1','.35','.1','.1','-glb_update_us','1','-glb_gcn_update_us','15','-stop_when_all_flows_complete']
        for mode in ('H-shadow','HG'):
            outputs=[]
            for enabled in ('0','1'):
                p=subprocess.run(base+['-mrc_glb_experiment',mode],env=dict(os.environ,HTSIM_A2A_QA_AGGREGATE=enabled,
                    HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_TRACE_FLOWS='',HTSIM_CONFLICT_ROUTE_FLOWS=''),
                    capture_output=True,text=True,timeout=40)
                if p.returncode and os.environ.get('HTSIM_TEST_GDB')=='1':
                    subprocess.run(['gdb','-batch','-ex','run','-ex','bt','--args',*base,'-mrc_glb_experiment',mode],
                        env=dict(os.environ,HTSIM_A2A_QA_AGGREGATE=enabled,HTSIM_FABRIC_AUDIT='1'),timeout=40)
                assert p.returncode==0,p.stdout[-1000:]+p.stderr
                outputs.append(p.stdout)
            clean=lambda s:[l.lstrip('.') for l in s.splitlines() if not l.lstrip('.').startswith(('A2a','ConflictNsccConfig '))]
            left,right=clean(outputs[0]),clean(outputs[1])
            if left!=right:
                from itertools import zip_longest
                for x,y in zip_longest(left,right):
                    if x!=y:raise AssertionError(('first original-line difference',x,y))
            fs=rows(outputs[1],'A2aFlow');assert len(fs)==9
            f={int(r['flow_id']):r for r in fs}
            for r in range(1,4):
                assert {f[2*r+i]['start_ps'] for i in (1,2)}=={str(max(int(f[2*r-i]['finish_ps']) for i in (0,1)))}
            assert int(f[65025]['start_ps'])==10000000000 and int(f[65025]['finish_ps'])>10000000000
            assert len(rows(outputs[1],'A2aBackgroundRoute'))==1
            assert rows(outputs[1],'ConflictCompletion')[0]['all_done']=='9'
            assert len(rows(outputs[1],'A2aNicIdle'))>0
        (d/'cm').write_text('Nodes 16\nConnections 64\n'+'\n'.join(
            f'{src}->8 id {src*8+i+1} start 0 size 528416' for src in range(8) for i in range(8))+'\n')
        stress=[]
        for enabled in ('0','1'):
            p=subprocess.run(base+['-mrc_glb_experiment','HG'],env=dict(os.environ,HTSIM_A2A_QA_AGGREGATE=enabled,
                HTSIM_FABRIC_AUDIT='1',HTSIM_CONFLICT_TRACE_FLOWS='',HTSIM_CONFLICT_ROUTE_FLOWS=''),capture_output=True,text=True,timeout=90)
            assert p.returncode==0,p.stderr;stress.append(p.stdout)
        assert metrics(stress[0])==metrics(stress[1]),'stress aggregation changed protocol'
        assert rows(stress[0],'NsccDiag')==rows(stress[1],'NsccDiag')
        fs=rows(stress[1],'A2aFlow');assert len(fs)==64 and sum(int(r['qa']) for r in fs)>0
        print('PASS aggregate off/on exact original output, 4 barriers, late background completion and physical ECMP')
        print('PASS aggregate stress neutrality, 64 QPs with actual QA')
if __name__=='__main__':main()
