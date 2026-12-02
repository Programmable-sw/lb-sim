import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from analyze_dynamic_hotspot_8mib import path_window

a=dict(route_bins=[dict(bin=18,packets=10,S0=3,stable_S0=1,S1=2,stable_S1=2)],
       qp_route_bins=[dict(flow_id=1,bin=18,packets=10,S0=3)])
w=path_window(a,180,210)
assert w['actual_S0_fraction']==.3 and w['EV_stable_S0_fraction']==.1
assert w['packets']==10 and w['end_us']==210
print('PASS actual physical path separated from stable EV and fixed common windows')
