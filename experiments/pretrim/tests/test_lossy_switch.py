import csv,json,subprocess,tempfile,unittest,sys
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
from traffic import ecmp
class LossySwitchTest(unittest.TestCase):
 def test_default_lossless_is_unchanged(self):
  plan=json.loads((BASE/'results/event-driven-trimming-nack-20261110/FROZEN.json').read_text())
  prior=next(t for t in plan['tasks'] if t['lb']=='ops' and t['consume_gbps']==0 and t['pause_duration_us']==50)
  with tempfile.TemporaryDirectory() as td:
   traffic=Path(td)/'traffic.csv'
   with (Path(prior['directory'])/'TRAFFIC.csv').open() as f:rows=list(csv.DictReader(f))[:4]
   with traffic.open('w') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
   cmd=list(prior['argv']);cmd[cmd.index('--traffic-csv')+1]=str(traffic)
   old=subprocess.run(cmd,capture_output=True,text=True,timeout=90);self.assertEqual(old.returncode,0)
   cmd[0]=str(BASE/'.build/htsim_pretrim')
   new=subprocess.run(cmd,capture_output=True,text=True,timeout=90);self.assertEqual(new.returncode,0)
   filtered='\n'.join(x for x in new.stdout.splitlines() if '"event":"switch_mode_config"' not in x)
   self.assertEqual(old.stdout.strip(),filtered.strip())
 def test_real_overflow_and_nic_pfc(self):
  plan=json.loads((BASE/'results/event-driven-trimming-nack-20261110/FROZEN.json').read_text())
  prior=next(t for t in plan['tasks'] if t['lb']=='ops' and t['consume_gbps']==0 and t['pause_duration_us']==200)
  with tempfile.TemporaryDirectory() as td:
   traffic=Path(td)/'traffic.csv'
   with traffic.open('w') as f:
    w=csv.DictWriter(f,fieldnames=['flow','role','communication_group','src','dst','spine','payload_bytes','start_us','qp_wire_pacing_gbps']);w.writeheader()
    for i in range(32):w.writerow(dict(flow=f'probe-{i}',role='healthy',communication_group='A2A-A',src=i,dst=112+i%2,spine=ecmp(41,i,112+i%2),payload_bytes=1048576,start_us=50,qp_wire_pacing_gbps=400))
   for threshold in ('off','100'):
    cmd=list(prior['argv']);cmd[0]=str(BASE/'.build/htsim_pretrim')
    for flag,value in {'--traffic-csv':str(traffic),'--trim-threshold':threshold,'--leaf-buffer-mib':'4'}.items():cmd[cmd.index(flag)+1]=value
    cmd+=['--switch-mode','lossy']
    p=subprocess.run(cmd,capture_output=True,text=True,timeout=120)
    self.assertEqual(p.returncode,0,p.stderr[-2000:])
    e=[json.loads(x) for x in p.stdout.splitlines()]
    self.assertTrue(any(x['event']=='nic_pfc_xoff' for x in e))
    self.assertFalse(any(x['event']=='PFC_TX' for x in e))
    self.assertEqual(sum(x['event']=='flow_complete' for x in e),32)
    b=next(x for x in e if x['event']=='budget_status');self.assertTrue(b['run_valid']);self.assertTrue(b['final_drained'])
    overflow=[x for x in e if x['event']=='trim' and x.get('reason')=='buffer_overflow']
    if threshold=='off':
     self.assertTrue(overflow)
     self.assertTrue(any(not x['lh'] for x in overflow),'Exercise upstream trim and multi-hop header delivery')
    self.assertTrue(all(not x['pretrim'] for x in overflow))
