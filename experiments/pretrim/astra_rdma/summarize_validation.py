"""Summarize completed acceptance cases; never infer success from process exit alone."""
import csv
import json
from pathlib import Path
import sys

root=Path(sys.argv[1])
rows=[]
for name in ('a2a4-1MiB','a2a4-two-rounds','a2a64-16KiB','a2a64-1MiB'):
    d=root/name
    result=json.loads((d/'RESULT.json').read_text())
    checks=json.loads((d/'CHECKS.json').read_text())
    assert result['valid'] and checks['budget_status']['run_valid']
    assert json.loads((d/'PROCESS.json').read_text())['exit_code']==0
    task=json.loads((d/'TASK.json').read_text())
    resource=dict(line.split('=',1) for line in (d/'RESOURCE.txt').read_text().splitlines() if '=' in line)
    rows.append(dict(case=name,**result,**resource,binary_sha256=task['binary_sha256']))
with (root/'ACCEPTANCE.csv').open('w') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
lines=['# ASTRA–RDMA–htsim acceptance','',
       'No fault / no trim, OPS + mprdma_cc, seed41. JCT is the latest ASTRA rank-completion timestamp from workload start (0us), not the stale-timer drain timestamp.',
       '', '|Case|Messages|Payload MiB|JCT us|Wall s|Peak RSS MiB|RTO|Retransmit B|Fabric PAUSE link-us|',
       '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
for r in rows:
    lines.append(f"|{r['case']}|{r['messages']}|{r['payload_bytes']/1048576:.6f}|{r['jct_us']:.5f}|{r['wall_s']}|{int(r['max_rss_kib'])/1024:.2f}|{r['rto']}|{r['retransmit_bytes']}|{r['fabric_pause_link_us']:.5f}|")
lines += ['', 'All cases passed unique delivery, accounting and final drain checks. Per-message submission, host-consumption and ACK completion are in each MESSAGES.csv.', '',
          'Caveats: inherited same-Leaf routes traverse Spine; direct8 is not a strict global outstanding-QP cap. This is functional adapter validation, not a standard-topology performance claim. Native healthy_cct_us uses the old experiment time origin and is not an ASTRA JCT; use astra_rank_complete / this table. See docs/ASTRA_RDMA_HTSIM_ADAPTER.md.']
(root/'ACCEPTANCE.md').write_text('\n'.join(lines)+'\n')
print('\n'.join(lines))
