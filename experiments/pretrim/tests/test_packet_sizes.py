"""Packet-size contract and exact delivery across MSS boundaries, including recovery."""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build import BASE, BIN, ROOT

class PacketSizeTests(unittest.TestCase):
 def test_exact_bytes_and_tail_recovery(self):
  for size,fault in ((1,'none'),(4086,'none'),(4087,'none'),(4096,'payload-loss'),(8172,'none'),(8209,'ack-blackout')):
   with self.subTest(size=size,fault=fault), tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)/'traffic.csv'
    path.write_text('flow,role,communication_group,src,dst,spine,payload_bytes,start_us,qp_wire_pacing_gbps\nprobe,healthy,probe,0,112,1,%d,20,400\n'%size)
    args=json.loads((BASE/'tests/fixtures/reps.json').read_text())['args']
    args[args.index('--traffic-csv')+1]=str(path)
    args+=['--lb-implementation','artifact','--a2a-cc','nscc','--rx-mode','normal','--trim-threshold','off','--unordered-test-fault',fault]
    r=subprocess.run([str(BIN)]+args,cwd=ROOT,capture_output=True,text=True,timeout=120)
    self.assertEqual(r.returncode,0,r.stderr)
    events=[json.loads(l) for l in r.stdout.splitlines()]
    cfg=next(e for e in events if e['event']=='resolved_config')
    self.assertEqual((cfg['data_mtu_bytes'],cfg['max_payload_bytes'],cfg['packet_header_bytes']),(4150,4086,64))
    budget=next(e for e in events if e['event']=='budget_status')
    self.assertTrue(budget['run_valid']);self.assertTrue(budget['final_drained'])
    summary=next(e for e in events if e['event']=='summary')
    self.assertEqual(summary['offered_bytes'],size)
    self.assertEqual(summary['delivered_unique_bytes'],size)
    self.assertEqual(summary['application_available_bytes'],size)
    tx=[e for e in events if e['event']=='tx_start' and e['port']=='nic0-leaf0' and e['priority']=='data']
    self.assertTrue(tx);self.assertTrue(all(64<e['wire_bytes']<=4150 for e in tx))
    self.assertTrue(any(e['wire_bytes']==(size-1)%4086+1+64 for e in tx))
    for e in events:
     if e['event']=='port_enqueue' and e['priority']=='data':self.assertEqual(e['memory_bytes'],e['wire_bytes'])
    if fault=='none':
     self.assertEqual(len(tx),(size+4085)//4086)
     feedback=[e for e in events if e['event']=='artifact_ack_feedback']
     self.assertEqual(sum(e['newly_acked_bytes'] for e in feedback),size)

 def test_rto_deadline_by_switch_mode(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'one-packet.csv'
   path.write_text('flow,role,communication_group,src,dst,spine,payload_bytes,start_us,qp_wire_pacing_gbps\nprobe,healthy,probe,0,112,1,4086,20,400\n')
   for mode,expected in [('lossless',2000),('lossy',1000)]:
    for transport in ['unordered','limited-ooo']:
     with self.subTest(mode=mode,transport=transport):
      args=json.loads((BASE/'tests/fixtures/reps.json').read_text())['args']
      for key,value in {'--traffic-csv':str(path),'--rx-mode':'normal','--trim-threshold':'off','--hybrid-qp':'off','--transport-profile':transport}.items():
       args[args.index(key)+1]=value
      run=subprocess.run([str(BIN),*args,'--switch-mode',mode],cwd=ROOT,
                         capture_output=True,text=True,check=True,timeout=60)
      events=(json.loads(line) for line in run.stdout.splitlines())
      arms=[e for e in events if e['event'] in ('rto_arm','unordered_rto_arm')]
      self.assertEqual(len(arms),1)
      self.assertAlmostEqual(arms[0]['deadline_us']-arms[0]['time_us'],expected)
