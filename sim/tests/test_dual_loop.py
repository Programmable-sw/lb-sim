import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from run_dual_loop import flows_for,normal_command,expected_p0,Audit
def main():
    nics={(l,n):l*16+n for l in range(8) for n in range(16)}
    mapper=lambda fid,e,s:e%8
    for scene,phase in [('A',150),('A',155),('A',160),('B',150)]:
        fs=flows_for(scene,phase,nics,{l:0 for l in range(8)},{(l,s):s for l in range(8) for s in range(8)},mapper)
        fg=[x for x in fs if not x['background']];bg=[x for x in fs if x['background']]
        assert len(fg)==(16 if scene=='A' else 32) and len(bg)==32
        assert sum(f['size'] for f in fg)==128<<20
        assert not({f['dst'] for f in fg}&{f['dst'] for f in bg})
        assert all(f['spine']==0 and f['size']==128<<10 for f in bg)
        assert sorted(set(f['start'] for f in bg))==[(phase+30*j)*1000000 for j in range(4)]
    c=normal_command(['bin','-experiment_downlink','0','4','0','200000','-mrc_glb_experiment','H','-tm','x','-o','x'],'new','out','H-shadow')
    assert '-experiment_downlink' not in c and c[c.index('-mrc_glb_experiment')+1]=='H-shadow'
    cs={i:dict(available=1,level=3) for i in range(8)}
    assert expected_p0(cs)==.125
    cs[0]['level']=0;assert expected_p0(cs)==.25
    cs={i:dict(available=1,level=0 if i else 3) for i in range(8)}
    assert expected_p0(cs)==0
    a=Audit([dict(id=1,background=False)],'HG',150,{i:i for i in range(8)})
    a.sample('ConflictRoute',dict(kind='data',flowid=1,time_ps=0))
    assert a.samples[0]['tag']=='ConflictRoute' and a.samples[0]['kind']=='data'
    print('PASS fixed eight-run traffic, total128MiB, destination isolation, all400G command')
if __name__=='__main__':main()
