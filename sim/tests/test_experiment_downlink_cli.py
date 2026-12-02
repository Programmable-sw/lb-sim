"""Real CLI and one actual ECMP packet prove one-direction serialization intervention."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from run_mrc_glb_conflict import inherited,command,BINARY,HASH,fields,ROOT

def rows(s,tag):return [fields(l) for l in s.splitlines() if l.startswith(tag+' ')]
def main():
    with tempfile.TemporaryDirectory(prefix='physical-downlink-') as td:
        d=Path(td);cm=d/'input.cm'
        cm.write_text('Nodes 128\nConnections 1\n0->64 id 101 start 0 size 4096 lb ecmp cc dcqcn ecmp_entropy 0\n')
        base=inherited();env=dict(os.environ,HTSIM_A2A_QA_AGGREGATE='1',HTSIM_CONFLICT_TRACE_FLOWS='',HTSIM_CONFLICT_ROUTE_FLOWS='101')
        def run(extra):
            return subprocess.run(command(base,cm,d/'log.dat','H',200)+extra,cwd=ROOT,env=env,capture_output=True,text=True,timeout=30)
        probe=run([]);assert probe.returncode==0,probe.stderr
        fib=next(r for r in rows(probe.stdout,'ConflictFib') if r['leaf']=='0' and r['spine']=='0')
        salt=next(r['hash_salt'] for r in rows(probe.stdout,'ConflictSwitch') if r['leaf']=='0')
        entropy=None
        for fid in range(101,201):
            for ent in range(8):
                idx=int(subprocess.check_output([str(HASH),str(fid),str(ent),salt,'8'],text=True))
                if idx==int(fib['index']):entropy=ent;break
            if entropy is not None:break
        assert entropy is not None
        env['HTSIM_CONFLICT_ROUTE_FLOWS']=str(fid)
        cm.write_text(f'Nodes 128\nConnections 1\n0->64 id {fid} start 0 size 4096 lb ecmp cc dcqcn ecmp_entropy {entropy}\n')
        normal=run([]);same=run(['-experiment_downlink','0','4','0','400000'])
        assert same.returncode==0,'missing physical constructor-rate override: '+same.stderr[-1000:]
        slow=run(['-experiment_downlink','0','4','0','200000']);assert slow.returncode==0,slow.stderr
        n=rows(normal.stdout,'A2aFlow')[0];a=rows(same.stdout,'A2aFlow')[0];s=rows(slow.stdout,'A2aFlow')[0]
        assert n==a,'explicit400G altered protocol output'
        assert int(s['finish_ps'])-int(n['finish_ps'])==83200,'actual packet did not acquire doubled physical serialization'
        cfg=rows(slow.stdout,'ExperimentDownlink')[0]
        assert cfg['down_bps']=='200000000000' and cfg['up_bps']=='400000000000'
        assert cfg['wire_bytes']=='4160' and cfg['drain_ps']=='166400' and cfg['matched']=='1'
        assert any(r['actual_spine']=='0' for r in rows(slow.stdout,'ConflictRoute') if r['location']=='source-up')
        invalid=run(['-experiment_downlink','0','4','1','200000'])
        assert invalid.returncode!=0 and 'physical member' in invalid.stderr
        c=command(base,cm,d/'log.dat','H',200);i=c.index('-mrc_glb_experiment');del c[i:i+2]
        rejected=subprocess.run(c+['-experiment_downlink','0','4','0','200000'],cwd=ROOT,capture_output=True,text=True,timeout=30)
        assert rejected.returncode!=0 and 'explicit' in rejected.stderr
        print('PASS exact physical single-packet serialization, reverse isolation,400G neutrality and invalid-target rejection')
if __name__=='__main__':main()
