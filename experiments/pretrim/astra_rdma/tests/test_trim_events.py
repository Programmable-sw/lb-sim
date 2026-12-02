"""A recovery pass alone is insufficient: require actual policy execution."""
import json
import subprocess
import sys
p=subprocess.run(sys.argv[1:],stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
assert p.returncode==0,p.stderr[-4000:]
events=[json.loads(l) for l in p.stdout.splitlines() if l.startswith('{')]
summary=next(e for e in events if e.get('event')=='summary')
assert summary['trimmed_packets']>0,summary
assert summary['retransmit_bytes']>0,summary
assert summary['offered_bytes']==summary['delivered_unique_bytes']==16777216
budget=next(e for e in events if e.get('event')=='budget_status')
assert budget['run_valid'] and budget['final_drained'],budget
print(sys.argv[2:], 'trim=',summary['trimmed_packets'],'retransmit=',summary['retransmit_bytes'])
