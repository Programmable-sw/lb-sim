from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from analyze_glb_weight_audit import selections,pfc,cv

def main():
    row=dict(count=100,level_vector_changes=0,membership_tie_changes=0,
             membership_quality_changes=0,chosen_spines='0:100,')
    result=selections([row],4)
    assert abs(result['chosen_cv']-3**.5)<1e-12
    assert cv([1,1,1,1])==0
    totals=pfc([dict(kind='nic',direction='nic-leaf',episodes=10,blocked_ps=20),
                dict(kind='fabric',direction='leaf-spine',episodes=2,blocked_ps=3)])
    assert totals['all']['episodes']==12 and totals['fabric']['episodes']==2
    assert totals['nic']['blocked_ps']==20
    print('PASS path-CV includes zero-load choices and NIC/fabric PFC grouping')

if __name__=='__main__':main()
