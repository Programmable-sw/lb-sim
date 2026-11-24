import json,subprocess,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build import BASE,BIN,ROOT
from traffic import ecmp
class EventResumeNetwork(unittest.TestCase):
 def execute(self,mode,lb='ops',fault=None):
  c=json.loads((BASE/f'tests/fixtures/{lb}.json').read_text())['args']
  with tempfile.TemporaryDirectory()as tmp:
   traffic=Path(tmp)/'traffic.csv';text=(BASE/'tests/fixtures/reliability.csv').read_text()
   text+=f'same-leaf-R,background,micro,114,112,{ecmp(13,114,112)},1048576,20,100\n';traffic.write_text(text)
   c[c.index('--traffic-csv')+1]=str(traffic)
   c+=['--lb-implementation','artifact','--a2a-cc','dctcp_variant','--pretrim-flow-control','on','--pretrim-fc-event-resume',mode]
   if fault:c+=['--unordered-test-fault',fault]
   p=subprocess.run([str(BIN)]+c,cwd=ROOT,capture_output=True,text=True,timeout=120)
  self.assertEqual(p.returncode,0,p.stderr);events=[json.loads(l)for l in p.stdout.splitlines()]
  summary=next(e for e in events if e['event']=='pretrim_fc_resume_summary')
  self.assertGreater(summary['generated'],0);self.assertEqual(summary['generated'],summary['received']);self.assertEqual(summary['lost'],0)
  self.assertTrue(next(e for e in events if e['event']=='budget_status')['run_valid'])
  self.assertTrue(next(e for e in events if e['event']=='budget_status')['final_drained'])
  records={(e['psn'],e['attempt']):e for e in events if e['event']=='pretrim_fc_resume_record'}
  for e in events:
   if e['event']=='pretrim_fc_resume_nack_epoch':self.assertEqual(e['episode'],records[e['psn'],e['attempt']]['episode'])
   if e['event']=='pretrim_fc_resume_generate'and mode!='Batched':self.assertAlmostEqual(e['time_us']-e['xon_us'],12 if mode=='E1'else 0,places=5)
   if e['event']=='pretrim_fc_resume_tx'and e['src']==114:self.assertEqual(e['port'],'leaf7-nic114')
   if e['event']=='pretrim_fc_resume_unlock':self.assertEqual(e['missing_before'],e['missing_after'])
  for n in [e for e in events if e['event']=='pretrim_fc_resume_generate']:
   hops=[e for e in events if e['event']=='pretrim_fc_resume_tx'and (e['src'],e['dst'],e['episode'],e['sequence'])==(n['src'],n['dst'],n['episode'],n['sequence'])]
   self.assertEqual(len(hops),1 if n['src']//16==n['dst']//16 else 3)
   rx=next(e for e in events if e['event']=='pretrim_fc_resume_rx'and(e['src'],e['dst'],e['episode'],e['sequence'])==(n['src'],n['dst'],n['episode'],n['sequence']))
   self.assertGreater(rx['time_us'],n['time_us']+.5)
  if mode=='Batched':
   plans=[e for e in events if e['event']=='pretrim_fc_resume_batch_plan'];self.assertTrue(plans)
   self.assertEqual(len({e['base_us']for e in plans}),1)
   seen=set()
   for e in plans:
    k=(e['src'],e['dst'],e['pg'],e['episode']);self.assertNotIn(k,seen);seen.add(k)
    self.assertGreaterEqual(e['scheduled_us'],e['xon_us'])
    self.assertAlmostEqual((e['scheduled_us']-e['base_us'])%16,e['batch']*4,places=5)
   emitted=[e for e in events if e['event']=='pretrim_fc_resume_batch_emit']
   self.assertTrue(emitted)
   for e in emitted:self.assertAlmostEqual(e['time_us'],e['scheduled_us'],places=5)
 def test_e0(self):self.execute('E0')
 def test_e1(self):self.execute('E1')
 def test_batched(self):self.execute('Batched')
 def test_native_lb_and_recovery(self):
  for lb in ('reps','mprdma'):
   with self.subTest(lb=lb):self.execute('E0',lb)
 def test_ack_blackout(self):self.execute('E1','reps','ack-blackout')
