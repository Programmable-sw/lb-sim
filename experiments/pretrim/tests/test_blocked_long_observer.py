import json,subprocess,tempfile,unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build import BASE,BIN,ROOT
class BlockedLongObserverTest(unittest.TestCase):
 def test_observer_does_not_change_events(self):
  args=json.loads((BASE/'tests/fixtures/ops.json').read_text())['args']
  with tempfile.TemporaryDirectory()as d:
   traffic=Path(d)/'traffic.csv';traffic.write_text((BASE/'tests/fixtures/reliability.csv').read_text().replace('bg-to-R','R-long-bg'))
   args[args.index('--traffic-csv')+1]=str(traffic)
   values=[];count=0
   for mode in ('off','on'):
    p=subprocess.run([str(BIN)]+args+['--blocked-long-diagnostics',mode],cwd=ROOT,text=True,capture_output=True,check=True,timeout=120)
    events=[json.loads(l)for l in p.stdout.splitlines()];observed=[e for e in events if e['event']=='blocked_long_event']
    if mode=='on':
     self.assertTrue(observed);self.assertTrue(all(e['protocol']=='dcqcn'and e['cc']=='dcqcn'for e in observed));self.assertTrue({'rx_unique_admit','nic_rx_consume','pacing_reserve','pacing_dequeue'}<={e['kind']for e in observed})
    values.append([e for e in events if e['event']!='blocked_long_event'])
   self.assertEqual(values[0],values[1])
