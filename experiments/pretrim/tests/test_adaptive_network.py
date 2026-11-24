import csv,json,subprocess,tempfile,unittest,sys
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
from traffic import ecmp,write

class AdaptiveNetworkTest(unittest.TestCase):
 def test_real_gate_and_delayed_formula(self):
  old=json.loads((BASE/'results/pure-dual-a2a-1024k-screen-v2-20261110/FROZEN.json').read_text())['tasks']
  prior=next(t for t in old if t['lb']=='ops' and t['consume_gbps']==0 and t['pause_duration_us']==200)
  with tempfile.TemporaryDirectory() as td:
   traffic=Path(td)/'input.csv'
   write(traffic,[dict(flow=f'p-{i}',role='healthy',communication_group='A2A-A',src=i,dst=112+i%2,spine=ecmp(41,i,112+i%2),payload_bytes=1048576,start_us=50,qp_wire_pacing_gbps=400) for i in range(16)])
   cmd=list(prior['argv']);cmd[0]=str(BASE/'.build/htsim_pretrim')
   for key,value in {'--traffic-csv':str(traffic),'--trim-threshold':'100'}.items():cmd[cmd.index(key)+1]=value
   p=subprocess.run(cmd+['--trim-adaptive-gamma','.25','--trim-poll-us','2','--trim-writeback-us','1'],capture_output=True,text=True,timeout=180)
   self.assertEqual(p.returncode,0,p.stderr[-2000:]);events=[json.loads(z) for z in p.stdout.splitlines()]
   installs=[e for e in events if e['event']=='adaptive_threshold_install'];trims=[e for e in events if e['event']=='adaptive_trim']
   self.assertTrue(installs);self.assertTrue(trims)
   for e in installs:
    self.assertAlmostEqual(e['time_us']-e['sample_us'],1,places=5)
    self.assertEqual(e['threshold_bytes'],int((e['shared_free']+e['egress_bytes'])/33))
   state={};installed={}
   for e in events:
    if e['event']=='NIC_PFC_RX':state[e['port']]=e['xoff']
    if e['event']=='PFC_RX' and 'paused_port' in e:state[e['paused_port']]=e['xoff']
    if e['event']=='leaf_data_pause':state[e['port']]=True
    if e['event'] in ('leaf_data_resume','leaf_pfc_expire'):state[e['port']]=False
    if e['event']=='adaptive_threshold_install':installed[e['port']]=e['threshold_bytes']
    if e['event']=='adaptive_trim':
     self.assertTrue(state.get(e['port']))
     self.assertEqual(e['threshold_bytes'],installed[e['port']])
   budget=next(e for e in events if e['event']=='budget_status')
   self.assertTrue(budget['run_valid']);self.assertTrue(budget['final_drained'])
   self.assertEqual(sum(e['event']=='flow_complete' for e in events),16)
   # NoFault must not trim even though the adaptive timer runs.
   cmd[cmd.index('--rx-mode')+1]='normal'
   p=subprocess.run(cmd+['--trim-adaptive-gamma','.25'],capture_output=True,text=True,timeout=180)
   self.assertEqual(p.returncode,0)
   self.assertNotIn('"event":"adaptive_trim"',p.stdout)

if __name__=='__main__':unittest.main()
