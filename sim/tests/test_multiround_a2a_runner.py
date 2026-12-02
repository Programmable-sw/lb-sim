import importlib.util
import sys
from pathlib import Path
from collections import Counter, defaultdict

ROOT = Path(__file__).resolve().parents[2]
path = ROOT / 'experiments/n-mrc/run_multiround_a2a.py'
sys.path.insert(0,str(path.parent))
spec = importlib.util.spec_from_file_location('multiround', path)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

def test_graph():
    text, meta = runner.traffic_text(nodes=16, rounds=4, parallel=8,
                                    mib_per_source=64, incast_end_us=1000)
    lines = text.splitlines()
    a2a = [line for line in lines if '->' in line and ' cc dcqcn' not in line]
    assert len(a2a) == 4 * 16 * 15
    assert meta['incast_flows'] == 80
    roots = Counter()
    tail = Counter()
    targets = defaultdict(list)
    barriers = set(meta['barriers'])
    ids = set()
    for line in a2a:
        tokens = line.split()
        src, dst = map(int, tokens[0].split('->'))
        fid = int(tokens[tokens.index('id')+1]); ids.add(fid)
        r = (fid-1)//240
        assert src != dst
        assert int(tokens[tokens.index('size')+1]) == (64<<20)//15
        if 'start' in tokens or int(tokens[tokens.index('trigger')+1]) in barriers:
            roots[r,src] += 1
            if r:
                assert int(tokens[tokens.index('trigger')+1]) == meta['barriers'][r-1]
        if 'trigger' in tokens:
            targets[int(tokens[tokens.index('trigger')+1])].append(fid)
        if 'send_done_trigger' in tokens:
            trigger = int(tokens[tokens.index('send_done_trigger')+1])
            if trigger in barriers:
                tail[trigger] += 1
            else:
                assert trigger == fid + 8
    assert len(ids)==960
    assert set(roots.values()) == {8} and len(roots)==64
    assert set(tail.values())=={128}
    assert all(len(targets[b])==128 for b in barriers)
    for r in range(4):
        pairs={tuple(map(int,line.split()[0].split('->'))) for line in a2a[r*240:(r+1)*240]}
        assert len(pairs)==240
    for b in barriers:
        assert f'trigger id {b} barrier count 128' in text

def test_round_parser():
    text='startflow Roce_0_1 at 0\nFlow Roce_0_1 1 finished at 10 total bytes 1 bg traffic 0 flowid 1\nstartflow Roce_0_1 at 10\nFlow Roce_0_1 1 finished at 25 total bytes 1 bg traffic 0 flowid 2\n'
    rows=runner.round_results(text, 2, 1)
    assert [r['cct_us'] for r in rows]==[10,15]

def test_future_background_not_required():
    output='startflow Roce_0_1 at 0\nstartflow Roce_1_0 at 0\nFlow Roce_0_1 1 finished at 10 total bytes 1 bg traffic 0 flowid 1\nFlow Roce_1_0 1 finished at 10 total bytes 1 bg traffic 0 flowid 2\nProgressDiag sim_time_us=10 completed_foreground=2 total_foreground=2 reason=foreground_complete\n'
    meta={'rounds':1,'flows_per_round':2,'nodes':2,'parallel':1,
          'a2a_ids':(1,2),'incast_ids':(3,10),'incast_flows':8,'incast_end_us':1000}
    cell={'metadata':meta,'buffer_mib':20,'scheme':'ecmp'}
    metrics,_=runner.parse_cell(output,cell,0)
    assert metrics['complete'] and metrics['incast_completed']==0
    assert metrics['incast_started']==0

def test_incomplete_has_no_cct():
    output='startflow Roce_0_1 at 0\nFlow Roce_0_1 1 finished at 10 total bytes 1 bg traffic 0 flowid 1\n'
    meta={'rounds':2,'flows_per_round':2,'nodes':2,'parallel':1,
          'a2a_ids':(1,4),'incast_ids':(5,12),'incast_flows':8,'incast_end_us':1000}
    metrics,rows=runner.parse_cell(output,{'metadata':meta,'buffer_mib':20,'scheme':'ecmp'},124)
    assert not metrics['complete'] and metrics['a2a_cct_us'] is None
    assert all(row['cct_us'] is None for row in rows)

if __name__=='__main__':
    test_graph(); test_round_parser();test_future_background_not_required();test_incomplete_has_no_cct()
    print('multiround graph and round parser passed')
