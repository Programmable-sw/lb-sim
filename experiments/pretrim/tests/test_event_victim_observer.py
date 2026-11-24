"""Read-only instrumentation must leave every original event unchanged."""
import json,subprocess,tempfile,unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build import BASE,BIN,ROOT
from traffic import ecmp
class EventVictimObserverTest(unittest.TestCase):
 def test_observer_equivalence(self):
  args=json.loads((BASE/'tests/fixtures/ops.json').read_text())['args']
  with tempfile.TemporaryDirectory()as tmp:
   p=Path(tmp)/'traffic.csv';p.write_text((BASE/'tests/fixtures/reliability.csv').read_text()+f'H-short-audit,background,H-short,28,118,{ecmp(13,28,118)},16384,280,100\n');args[args.index('--traffic-csv')+1]=str(p)
   values=[]
   for enabled in (False,True):
    c=[str(BIN)]+args+(['--event-victim-diagnostics','on']if enabled else[])
    r=subprocess.run(c,cwd=ROOT,text=True,capture_output=True,timeout=120);self.assertEqual(r.returncode,0,r.stderr)
    a=[json.loads(l)for l in r.stdout.splitlines()];diag=[e for e in a if e['event'].startswith('event_victim_')]
    if enabled:
     self.assertTrue(diag);kinds={e.get('kind')for e in diag};self.assertTrue({'packet_send','source_packet_tx','packet_hop_tx_start','rx_unique_admit','ack_arrive'}<=kinds)
     self.assertTrue(any(e['event']=='event_victim_mmu'for e in diag))
    values.append([e for e in a if not e['event'].startswith('event_victim_')])
   self.assertEqual(values[0],values[1])
