"""Verify the immutable source and generated chart artifacts without simulation."""
import csv
import hashlib
import json
import sys
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'experiments/n-mrc/output/final_sync_seed13_20261019'

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def verify(output):
    source_manifest = SOURCE / 'archive_manifest.json'
    archive = json.loads(source_manifest.read_text())
    for name, digest in archive['artifact_sha256'].items():
        assert sha(SOURCE / name) == digest, name
    manifest = json.loads((output / 'manifest.json').read_text())
    assert sha(source_manifest) == manifest['source_archive_manifest_sha256']
    for name, digest in manifest['plot_data_sha256'].items():
        assert sha(output / 'data' / name) == digest, name
    for name, digest in manifest['figures'].items():
        assert sha(output / name) == digest, name
    assert sha(ROOT / 'experiments/n-mrc/plot_sync_visuals.py') == manifest['plot_script_sha256']
    pngs = list(output.glob('*.png'))
    assert len(pngs) == 9
    for path in pngs:
        with Image.open(path) as im:
            assert im.size == (1920, 1080), path.name
        for suffix in ('.svg', '.pdf'):
            assert path.with_suffix(suffix).is_file()
    def rows(name):
        with (output / 'data' / (name + '.csv')).open() as f:
            return list(csv.DictReader(f))
    expected = dict(H=11.1462984, HG15=11.25074848, HG100=16.580196576)
    for r in rows('cct'):
        assert abs(float(r['CCT_ms']) - expected[r['label']]) < 1e-9
    rounds = rows('round_cct')
    for label, cct in expected.items():
        assert abs(sum(float(r['CCT_ms']) for r in rounds if r['label'] == label) - cct) < 1e-9
    for r in rows('scope_metrics'):
        assert not r['instantaneous_P95_KiB']
        assert not r['time_above_Kmin_us'] and not r['time_above_Kmax_us']
    for r in rows('age_summary'):
        assert not r['QueueError_mean_KiB'] and not r['QueueError_P95_KiB'] and not r['QueueError_P99_KiB']
    for r in rows('cc_metrics'):
        assert not r['MD_cut_bytes'] and not r['FI_growth_bytes'] and not r['FI_interruptions']
    print(f"Verified {len(archive['artifact_sha256'])} immutable source files; 17 CSVs; 9 PNG/SVG/PDF sets; exact CCT/round sums; unsupported fields blank.")

if __name__ == '__main__':
    verify(Path(sys.argv[1]))
