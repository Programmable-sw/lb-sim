import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from run_dynamic_hotspot_check import make_flows,StreamCheck,make_command
from summarize_dynamic_hotspot_check import window_stats

def main():
    nics={(l,n):l*16+n for l in range(8) for n in range(16)}
    fib={(l,s):s for l in range(8) for s in range(8)}
    flows=make_flows(nics,{l:0 for l in range(8)},fib,lambda fid,e,s:e%8)
    fg=[f for f in flows if not f['background']];bg=[f for f in flows if f['background']]
    assert len(fg)==16 and len(bg)==496
    assert all(f['size']==3<<20 and f['start']==0 for f in fg)
    for j in range(62):
        group=[f for f in bg if f['wave']==j]
        assert len(group)==8 and len({f['dst'] for f in group})==8
        assert all(f['start']==(150+30*j)*1000000 and f['size']==128<<10 and f['spine']==j%2 for f in group)
    assert max(f['start'] for f in bg)==1980000000
    eight=make_flows(nics,{l:0 for l in range(8)},fib,lambda fid,e,s:e%8,foreground_mib=8)
    assert [f for f in eight if f['background']]==bg
    assert all(f['size']==8<<20 for f in eight if not f['background'])
    c=make_command(['sim','-tm','old','-o','old','-mrc_glb_experiment','H','-end','100000','-stop_when_all_flows_complete'],'new','out')
    assert c[c.index('-end')+1]=='100000' and '-stop_when_all_flows_complete' in c
    hg=make_command(c,'new','out',mode='HG')
    assert hg[hg.index('-mrc_glb_experiment')+1]=='HG'
    gs=StreamCheck(eight,{i:i for i in range(8)},mode='HG')
    gs.consume('ConflictRoute time_ps=1 flowid=1 kind=data location=source-up psn=1 attempt=0 ev=0 stable=0 actual=1 stable_spine=0 actual_spine=1 background=0 queue=LS0->US1(0)\n')
    assert gs.route_bins[0]['stable_S0']==1 and gs.route_bins[0]['S1']==1
    s=StreamCheck(flows,{i:i for i in range(8)},sample_cap=5)
    for i in range(20):
        s.consume(f'ConflictRoute time_ps={i*30000000+1} flowid=1 kind=data location=source-up psn={1+i*4096} attempt=0 ev=0 stable=0 actual=0 stable_spine=0 actual_spine=0 background=0 queue=LS0->US0(0)\n')
    assert sum(b['packets'] for b in s.route_bins.values())==20 and len(s.samples)==5
    assert s.counters['sample_dropped']==15
    s.ev_feedback[1,0]={'feedback':{'mark_ports':['US0->LS_4(0)']}}
    s.consume('ConflictEvState flow_id=1 ts_ps=700000000 EV=0 old=1 new=2 cause=TRIM\n')
    assert s.counters['target_mark_to_skip_consumed']==0,'TRIM is not a skip-consumption event'
    a=dict(route_bins=[dict(bin=0,packets=10,S0=2,S1=1)],
        qp_route_bins=[dict(flow_id=1,bin=0,packets=6,S0=1),dict(flow_id=2,bin=0,packets=4,S0=1)])
    w=window_stats(a,0,10)
    assert w['S0_fraction']==.2 and w['per_QP_S0_fraction']=={'1':1/6,'2':.25}
    print('PASS frozen62wave input, no2ms termination, bounded samples preserve complete aggregates')
if __name__=='__main__':main()
