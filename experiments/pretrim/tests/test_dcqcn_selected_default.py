import sys,unittest,tempfile,subprocess
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from run_regular import apply_cc_profile
class SelectedDefault(unittest.TestCase):
 def test_regular_profile(self):
  args=[]
  for flag in ['--leaf-ecn-kmin-kib','--leaf-ecn-kmax-kib','--spine-ecn-kmin-kib','--spine-ecn-kmax-kib','--ecn-pmax']:args +=[flag,'0']
  a=apply_cc_profile(args,'dcqcn');d=dict(zip(a[::2],a[1::2]))
  self.assertEqual(d['--dcqcn-min-dec-percent'],'88')
  self.assertEqual(d['--dcqcn-model'],'dcqcn')
  self.assertEqual(d['--dcqcn-initial-rate-gbps'],'30')
  self.assertEqual(d['--leaf-ecn-kmin-kib'],'250');self.assertEqual(d['--spine-ecn-kmax-kib'],'1500')
  self.assertEqual(d['--dcqcn-hai-gbps'],'0.05');self.assertEqual(d['--dcqcn-recovery-us'],'30')
 def test_default_and_alpha_settlement(self):
  code=r'''
#include "dcqcn_mlx.h"
#include <cassert>
#include <cmath>
int main(){auto c=pretrim::DcqcnMlxConfig::selected_default();
assert(c.initial_alpha()==1 && !c.first_cnp_initialize && c.initial_gbps==30);
assert(c.g==1./256 && c.alpha_us==1 && c.cnp_us==1 && c.decrease_us==4);
assert(c.recovery_us==30 && c.ai_gbps==.02 && c.hai_gbps==.05);
assert(c.fast_cycles==1 && c.min_dec_percent==88 && c.byte_reset==2097088);
pretrim::DcqcnMlxState s(400,c);s.advance_alpha(100000000);assert(s.alpha()==1);
s.on_cnp_at(100000000);double a=1;bool marked=true;unsigned origin=100;
for(unsigned t=100;t<=160;t++){
 if(t>origin){a=(1-c.g)*a+(marked?c.g:0);marked=false;}
 if(t==100||t==103||t==104||t==140){s.on_cnp_at(t*1000000ULL);marked=true;}
 if(t==101||t==104||t==118||t==141||t==160){s.advance_alpha(t*1000000ULL);assert(std::abs(s.alpha()-a)<1e-12);}
}
}
'''
  with tempfile.TemporaryDirectory()as tmp:
   p=Path(tmp);(p/'test.cpp').write_text(code)
   subprocess.run(['g++','-std=c++11','-I'+str(BASE/'src'),str(p/'test.cpp'),'-o',str(p/'test')],check=True)
   subprocess.run([str(p/'test')],check=True)
if __name__=='__main__':unittest.main()
