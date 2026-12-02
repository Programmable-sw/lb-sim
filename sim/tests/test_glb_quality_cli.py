"""Tiny CLI validation; explicit legacy must preserve all protocol outcomes."""
import os
from pathlib import Path
import subprocess
import tempfile
from test_mrc_glb_protocol_smoke import BINARY, TOPOLOGY
from test_egress_audit_neutrality import metrics

def main():
    with tempfile.TemporaryDirectory(prefix='glb-quality-cli-') as tmp:
        d=Path(tmp);(d/'topo').write_text(TOPOLOGY)
        (d/'cm').write_text('Nodes 16\nConnections 1\n0->8 id 1 start 0 size 65536\n')
        base=[str(BINARY),'-o',str(d/'out'),'-tm',str(d/'cm'),'-topo',str(d/'topo'),
              '-nodes','16','-tiers','2','-paths','8','-linkspeed','400000',
              '-lb','glb','-cc','dctcp_variant','-queue_type','shared_buffer_ecn',
              '-shared_buffer_mb','20','-lossless_ecn_bytes','102400','409600',
              '-glb_factors','.35','.1','.35','.1','.1','-end','100','-seed','13']
        def run(options,audit='0'):
            return subprocess.run(base+options,capture_output=True,text=True,
                env=dict(os.environ,HTSIM_FABRIC_AUDIT=audit),timeout=15)
        a=run([]);b=run(['-glb_quality_profile','legacy'])
        assert a.returncode==b.returncode==0
        assert metrics(a.stdout)==metrics(b.stdout)
        combined=['-glb_quality_profile','combined','-glb_queue_reference_bytes','409600']
        d=run(combined)
        assert d.returncode==0, d.stdout+d.stderr
        threshold=run(['-glb_quality_profile','calibrated'])
        def thresholds(text):
            return next(line.split('thresholds=')[1].split()[0]
                        for line in text.splitlines() if line.startswith('GlbQualityConfig '))
        assert thresholds(d.stdout)==thresholds(threshold.stdout)
        assert 'queue_reference_bytes=409600' in d.stdout
        for options in (['-glb_quality_profile','calibrated'],
                        ['-glb_queue_reference_bytes','409600'],combined):
            off=run(options);on=run(options,'1')
            assert off.returncode==on.returncode==0
            assert metrics(off.stdout)==metrics(on.stdout)
        for options in (
            ['-glb_quality_thresholds','.2','.1','.3'],
            ['-glb_quality_thresholds','nan','.2','.3'],
            ['-glb_quality_thresholds','.1','.2'],
            ['-glb_queue_reference_bytes','-1'],
            ['-glb_quality_profile','calibrated','-glb_queue_reference_bytes','409600'],
            ['-glb_quality_thresholds','.1','.2','.3','-glb_queue_reference_bytes','409600'],
            ['-lb','ecmp','-glb_quality_profile','calibrated']):
            assert run(options).returncode!=0,options
        assert run(['-glb_quality_profile','combined']).returncode!=0
        print('PASS legacy neutrality, frozen B/D thresholds, B/C/D observer neutrality and eight invalid CLI cases')

if __name__=='__main__':main()
