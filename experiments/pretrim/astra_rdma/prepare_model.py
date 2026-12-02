"""Generate an isolated, hash-recorded model snapshot with additive API hooks.

Never edits the source model or historical builds. Exact anchors fail closed on
source drift. Protocol functions are reused, not reimplemented by the adapter.
"""
import hashlib
import json
from pathlib import Path
import shutil
import sys

def prepare(source, target):
    source, target = Path(source), Path(target)
    target.mkdir(parents=True, exist_ok=True)
    for p in source.iterdir():
        if p.is_file() and p.suffix in ('.h', '.inc', '.cpp'):
            shutil.copy2(p, target/p.name)
    if (source/'upstream').exists():
        shutil.copytree(source/'upstream', target/'upstream', dirs_exist_ok=True)
    p = target/'main.cpp'
    s = p.read_text()
    edits = [
        ('fc_source_tx(p);', 'fc_source_tx(p);astra_trace_tx(p);'),
        (' void trace(simtime_picosec at,const string&e,const string&f=""){',
         ' void trace(simtime_picosec at,const string&e,const string&f=""){astra_observe(at,e,f);'),
        (' void jct_flow_complete(const FlowState&f){',
         ' void jct_flow_complete(const FlowState&f){astra_sent(f);'),
        ('e.busy=false;check_rx_accounting(nic);',
         'e.busy=false;check_rx_accounting(nic);astra_consumed(p);'),
        ('public:\n void set_host_consume',
         '#include "model_hooks.inc"\npublic:\n void set_host_consume'),
    ]
    for before, after in edits:
        if s.count(before)!=1: raise RuntimeError('model hook anchor changed: '+before)
        s=s.replace(before,after)
    # Same OS1/alpha configuration used by the recent 64-point diagnostics.
    # This is an independent build specialization, not a change to the 128-NIC default.
    alpha_edits = [('free/8','free/16'), ('free_shared/8','free_shared/16'),
                   ('shared_free/8','shared_free/16'),
                   ('(mmu_shared_capacity(owner)-mmu_shared_used(owner))/8',
                    '(mmu_shared_capacity(owner)-mmu_shared_used(owner))/16')]
    for before,after in alpha_edits: s=s.replace(before,after)
    # Library embedding must not compile the unused standalone CLI entry.
    if s.count('\nint main(int argc,char**argv){') != 1:
        raise RuntimeError('standalone entry anchor changed')
    s = s.split('\nint main(int argc,char**argv){')[0] + '\n'
    p.write_text(s)
    # The rho conversion must use the same alpha as the MMU: 1/(1+1/16).
    rho = target/'ingress_margin_threshold.h'
    r = rho.read_text()
    for before,after in [('alpha=1/8','alpha=1/16'),('(8ULL*rho_ppm)','(16ULL*rho_ppm)'),
                         ('*8ULL*rho_ppm/9000000ULL','*16ULL*rho_ppm/17000000ULL')]:
        if r.count(before)!=1: raise RuntimeError('rho specialization anchor changed: '+before)
        r=r.replace(before,after)
    rho.write_text(r)
    manifest={str(p.relative_to(source)):hashlib.sha256(p.read_bytes()).hexdigest()
              for p in source.rglob('*') if p.is_file() and p.suffix in ('.h','.inc','.cpp')}
    (target/'SOURCE_MANIFEST.json').write_text(json.dumps(manifest,indent=2)+'\n')
    (target/'ADAPTER_TRANSFORM.json').write_text(json.dumps(
        {'hooks':edits,'alpha_specialization':alpha_edits},indent=2)+'\n')

if __name__=='__main__': prepare(sys.argv[1],sys.argv[2])
