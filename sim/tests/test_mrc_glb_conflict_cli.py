"""Actual CLI isolation gate, not configuration-string inspection."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
from test_mrc_glb_protocol_smoke import BINARY,TOPOLOGY
from test_egress_audit_neutrality import metrics

def rows(text,tag):
    return [dict(w.split('=',1) for w in l.split()[1:] if '=' in w)
            for l in text.splitlines() if l.startswith(tag+' ')]

def main():
    with tempfile.TemporaryDirectory(prefix='mrc-glb-isolation-') as tmp:
        d=Path(tmp);(d/'topo').write_text(TOPOLOGY)
        (d/'cm').write_text('Nodes 16\nConnections 3\n0->8 id 1 start 0 size 532480\n'
             '1->9 id 2 start 0 size 532480\n2->10 id 101 start 10000000 size 65536 lb ecmp cc dcqcn ecmp_entropy 3\n')
        base=[str(BINARY),'-o',str(d/'log.dat'),'-tm',str(d/'cm'),'-topo',str(d/'topo'),
            '-nodes','16','-tiers','2','-paths','8','-linkspeed','400000','-mtu','4096',
            '-lb','mrc-glb','-cc','nscc','-queue_type','shared_buffer_ecn','-shared_buffer_mb','20',
            '-lossless_ecn_bytes','102400','409600','-lossless_ecn_pmax','.2','-pfc','on',
            '-roce_rx_mode','sp','-seed','13','-end','2000','-ar_granularity','packet',
            '-glb_topk','4','-glb_factors','.35','.1','.35','.1','.1','-glb_update_us','1',
            '-glb_gcn_update_us','15','-stop_when_all_flows_complete']
        outputs={}
        for mode in ('H','HG','H-shadow'):
            samples=[]
            for trace in ('','1,2,101'):
                p=subprocess.run(base+['-mrc_glb_experiment',mode],env=dict(os.environ,
                    HTSIM_CONFLICT_TRACE_FLOWS=trace,HTSIM_FABRIC_AUDIT='1',
                    HTSIM_CONFLICT_PORT_AUDIT='1' if trace else '0'),
                    capture_output=True,text=True,timeout=30)
                assert p.returncode==0,p.stdout[-1000:]+p.stderr
                assert len(re.findall(r'finished at .* flowid \d+',p.stdout))==3
                samples.append(p.stdout)
            assert metrics(samples[0])==metrics(samples[1]),'observation changed protocol'
            outputs[mode]=samples[1]
            if mode=='HG':
                intervention=subprocess.run(base+['-mrc_glb_experiment',mode,'-mrc_qa_no_cut'],
                    env=dict(os.environ,HTSIM_CONFLICT_TRACE_FLOWS='1,2,101',HTSIM_FABRIC_AUDIT='1',
                             HTSIM_CONFLICT_PORT_AUDIT='1'),capture_output=True,text=True,timeout=30)
                assert intervention.returncode==0,intervention.stderr
                assert all(r['QA']=='0' for r in rows(samples[1],'ConflictNscc'))
                clean=lambda s:[l for l in s.splitlines() if not l.startswith('ConflictQaConfig ')]
                assert clean(intervention.stdout)==clean(samples[1]),'no-QA CLI path changed under no-cut'
                rejected=subprocess.run(base+['-mrc_qa_no_cut'],capture_output=True,text=True,timeout=30)
                assert rejected.returncode!=0 and 'diagnostic only' in rejected.stderr
            counters=rows(samples[1],'PaperGlbDiag')[0]
            gcn=int(counters['gcn_packets']) if 'gcn_packets' in counters else None
            if gcn is not None:assert (gcn>0)==(mode!='H')
        backgrounds=[]
        candidate_maps=[]
        for mode,text in outputs.items():
            candidate_maps.append(rows(text,'ConflictFib'))
            rs=rows(text,'ConflictRoute')
            fore=[r for r in rs if r['flowid'] in ('1','2') and r['location']=='source-up']
            data=[r for r in fore if r['kind']=='data']
            assert data
            assert all(r['ev']!='4294967295' for r in data)
            controls=[r for r in fore if r['kind']!='data']
            assert controls and all(r['actual']==r['stable'] for r in controls)
            if mode=='HG':assert any(r['actual']!=r['stable'] for r in data)
            else:assert all(r['actual']==r['stable'] for r in data)
            bg=[r['actual'] for r in rs if r['flowid']=='101' and r['kind']=='data' and r['location']=='source-up']
            assert bg and len(set(bg))==1; backgrounds.append(bg)
        assert backgrounds[0]==backgrounds[1]==backgrounds[2]
        assert candidate_maps[0] and candidate_maps[0]==candidate_maps[1]==candidate_maps[2], 'actual FIB permutation differs by mode'
        print('PASS CLI data/control isolation, common actual background mapping, H-shadow stable EV and diagnostic neutrality')

if __name__=='__main__':main()
