import json
import subprocess
import sys

p=subprocess.run([sys.argv[1],'fault'],check=True,capture_output=True,text=True)
events=[json.loads(line) for line in p.stdout.splitlines() if line.startswith('{')]
changes=[e for e in events if e.get('event')=='astra_causal' and e.get('kind')=='host_consume_rate']
assert [(e['time_us'],e['nic'],e['rate_gbps']) for e in changes]==[(1,56,200),(11,56,400)],changes
samples=[e for e in events if e.get('event')=='astra_queue_sample']
assert samples and samples[-1]['time_us']==20
assert all(e['xoff_bytes']==8192+e['shared_free']//16 for e in samples)
print('Exact NIC degradation/restoration, passive queue sampling and dynamic XOFF verified')
