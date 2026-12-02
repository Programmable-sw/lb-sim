import importlib.util
from pathlib import Path
import tempfile
import unittest
BASE=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('prepare_model',BASE/'prepare_model.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

class SnapshotTest(unittest.TestCase):
    def test_only_documented_hooks_and_alpha_specialization(self):
        source=BASE.parent/'src'
        original=(source/'main.cpp').read_bytes()
        with tempfile.TemporaryDirectory() as d:
            module.prepare(source,d)
            generated=(Path(d)/'main.cpp').read_text()
            self.assertNotIn('int main(int argc',generated)
            self.assertEqual(generated.count('astra_sent(f);'),1)
            self.assertEqual(generated.count('astra_consumed(p);'),1)
            self.assertEqual(generated.count('astra_observe(at,e,f);'),1)
            self.assertIn('xoff=8*KiB+free_shared/16',generated)
            self.assertIn('(mmu_shared_capacity(owner)-mmu_shared_used(owner))/16',generated)
            rho=(Path(d)/'ingress_margin_threshold.h').read_text()
            self.assertIn('*16ULL*rho_ppm/17000000ULL',rho)
            for p in source.rglob('*'):
                if p.is_file() and p.name not in ('main.cpp','ingress_margin_threshold.h') and p.suffix in ('.inc','.h'):
                    self.assertEqual(p.read_bytes(),(Path(d)/p.relative_to(source)).read_bytes())
        self.assertEqual(original,(source/'main.cpp').read_bytes())

if __name__=='__main__':unittest.main()
