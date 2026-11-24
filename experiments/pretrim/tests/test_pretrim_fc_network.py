import json,subprocess,sys,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build import BASE,BIN,ROOT

class FlowControlNetworkTests(unittest.TestCase):
 def execute(self,lb,fault='none',shared=False,fast=False,extra=False):
  c=json.loads((BASE/f'tests/fixtures/{lb}.json').read_text())['args']
  c[c.index('--traffic-csv')+1]=str(BASE/'tests/fixtures/reliability.csv')
  c[c.index('--trim-threshold')+1]='100'
  c+=['--lb-implementation','artifact','--a2a-cc','dctcp_variant','--pretrim-flow-control','on']
  if fast:c+=['--pretrim-fc-fast-resume','on']
  if extra:c+=['--pretrim-fc-extra-probe','on']
  if fault!='none':c+=['--unordered-test-fault',fault]
  with tempfile.TemporaryDirectory(prefix='fc-network-') as tmp:
   if shared:
    path=Path(tmp)/'TRAFFIC.csv'
    text=(BASE/'tests/fixtures/reliability.csv').read_text()
    text+='same-source-R,healthy,micro,0,112,1,2097152,20,100\n'
    text+='future-source-R,background,micro,12,112,2,262144,5000,100\n'
    # source0 -> NIC116 uses seed13's actual ECMP path.
    from traffic import ecmp
    text+=f'same-source-H,healthy,micro,0,116,{ecmp(13,0,116)},262144,100,100\n'
    path.write_text(text);c[c.index('--traffic-csv')+1]=str(path)
   p=subprocess.run([str(BIN)]+c,cwd=ROOT,capture_output=True,text=True,timeout=120)
  self.assertEqual(p.returncode,0,p.stderr)
  events=[json.loads(l) for l in p.stdout.splitlines()]
  fc=next(e for e in events if e['event']=='pretrim_fc_summary')
  self.assertEqual(fc['early_source_tx_violations'],0)
  if shared:
   future=[e for e in events if e['event']=='source_packet_tx' and e['flow']=='future-source-R']
   self.assertTrue(future)
   self.assertTrue(all(e['time_us']>=5000 for e in future))
  self.assertTrue(all(e['fct_us']>=0 for e in events if e['event']=='flow_complete'),'Flow started before its application start time')
  b=next(e for e in events if e['event']=='budget_status');self.assertTrue(b['run_valid']);self.assertTrue(b['final_drained'])
  domains=[e for e in events if e['event']=='pretrim_fc_domain_summary' and e['activations']]
  self.assertTrue(domains);self.assertTrue(all(e['dst']==112 for e in domains))
  tx=[e for e in events if e['event']=='pretrim_fc_tx' and e['probe']]
  self.assertTrue(tx)
  sent={};last={}
  for e in events:
   if e['event']=='pretrim_fc_tx':
    sent[e['src'],e['dst'],e['epoch'],e['psn'],e['attempt']]=e['time_us']
    if e['probe']:
     key=e['src'],e['dst']
     if key in last and not extra:self.assertGreaterEqual(e['time_us']-last[key]+1e-5,e['base_rtt_us'])
     last[key]=e['time_us']
   if e['event']=='pretrim_fc_ack':
    key=e['src'],e['dst'],e['epoch'],e['psn'],e['attempt']
    self.assertIn(key,sent);self.assertGreaterEqual(e['time_us'],sent[key])
  decreases=[e for e in events if e['event']=='artifact_nack_feedback' and e['pretrim'] and e['accepted']]
  if fault=='none':
   self.assertTrue(decreases)
   trimmed=[e for e in events if e['event']=='port_enqueue' and e.get('trimmed_header')]
   self.assertTrue(trimmed)
   self.assertTrue(all(e['wire_bytes']==64 and e['memory_bytes']==64 for e in trimmed))
  self.assertTrue(all(e['old_cwnd_bytes']==e['new_cwnd_bytes'] for e in decreases))
  if fast:
   successes=[e for e in events if e['event']=='pretrim_fc_ack']
   self.assertTrue(successes);self.assertTrue(all(e['state']==0 for e in successes))
  if extra:
   tx=[e for e in events if e['event']=='pretrim_fc_extra_tx']
   self.assertTrue(tx)
   self.assertEqual(len(tx),len({(e['src'],e['dst'])for e in tx}))
   self.assertTrue(all(abs(e['time_us']-e['scheduled_us'])<1e-5 for e in tx))
   total=next(e for e in events if e['event']=='pretrim_fc_extra_summary')
   self.assertEqual(total['payload_bytes'],len(tx)*4086)
   self.assertLessEqual(total['payload_bytes'],303104)
   self.assertTrue(all(e['state']==3 for e in events if e['event']=='pretrim_fc_extra_ack'))
 def test_extra_probe_all_lb(self):
  for lb in ('ops','reps','mprdma'):
   with self.subTest(lb=lb):self.execute(lb,extra=True)
 def test_all_lb_and_background(self):
  for lb in ('ops','reps','mprdma'):
   with self.subTest(lb=lb):self.execute(lb)
 def test_probe_ack_blackout_recovers(self):self.execute('reps','ack-blackout')
 def test_ordinary_loss_and_fc_coexist(self):self.execute('mprdma','payload-loss')
 def test_shared_destination_and_other_destination(self):self.execute('ops',shared=True)
 def test_fast_resume_all_lb(self):
  for lb in ('ops','reps','mprdma'):
   with self.subTest(lb=lb):self.execute(lb,fast=True)
 def test_fast_resume_ack_blackout(self):self.execute('reps','ack-blackout',fast=True)
 def test_fast_resume_future_qp(self):self.execute('ops',shared=True,fast=True)
