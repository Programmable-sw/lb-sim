import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from analyze_local_capacity_conflict import avoidance_onset,split_wait,pct,common_window
def main():
    bins=[dict(bin=0,count=1000,stable_bad=200),dict(bin=1,count=1000,stable_bad=150),
          dict(bin=2,count=1000,stable_bad=50),dict(bin=3,count=1000,stable_bad=60)]
    assert avoidance_onset(bins)==200
    assert avoidance_onset([dict(bin=0,count=1000,stable_bad=0)]+bins[1:]) is None
    assert avoidance_onset(bins[:3]) is None
    masks=[0]*32;masks[1]=100;masks[3]=200;masks[8]=300
    w=split_wait(masks)
    assert w['cwnd_alone_ps']==100 and w['cwnd_ps']==300 and w['psn_ps']==200 and w['nic_busy_ps']==300
    assert pct(list(range(8)))==7 # nearest rank; small-sample P99 is the maximum
    b=dict(bin=0,count=100,stable_bad=12,actual_bad=8,background_source_wire_bytes=1000,
           background_arrival_packets=1,healthy_spare_wire_bytes=100,
           **{'wire_S'+str(i):2000 for i in range(8)})
    c=common_window(dict(bins=[b],qp=[dict(FCT_us=150)]),100)
    assert c['S0_total_Gbps']==.16 and c['background_source_Gbps']==.08
    assert c['all_foreground_QPs_active_through_window']
    print('PASS preregistered sustained avoidance and nonexclusive constraint accounting')
if __name__=='__main__':main()
