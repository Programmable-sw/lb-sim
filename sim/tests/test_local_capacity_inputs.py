import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from run_local_capacity_conflict import foreground,background

def main():
    nics={(l,n):l*16+n for l in range(8) for n in range(16)}
    low=foreground(nics,2);medium=foreground(nics,4)
    assert len(low)==4 and len(medium)==16
    assert {(x['src'],x['dst']) for x in low}=={(0,64),(0,65),(1,64),(1,65)}
    assert all(x['size']==8<<20 and x['start']==0 for x in low+medium)
    # Deterministic stub only for generator shape; real hash verified by CLI/run gates.
    bg=background(nics,{l:0 for l in range(8)},{l:0 for l in range(8)},lambda fid,e,s:0)
    assert len(bg)==8 and len({x['dst'] for x in bg})==8
    assert sum(x['rate_mbps'] for x in bg)==160000
    assert all(x['size']==8<<20 and x['start']==0 and x['dst']>=68 and x['background'] for x in bg)
    print('PASS fixed4/16QP8MiB foreground and8x20G distinct-receiver DCQCN background')
if __name__=='__main__':main()
