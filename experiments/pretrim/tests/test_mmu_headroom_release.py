"""Exercise the actual production release body, without simulating a workload.

Extract its call site as well: packet-owned pool labels must not determine the
release order. This harness only replaces tracing and the event-driven checker.
"""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def release_source(source):
    start = source.index('void account_switch_release(')
    brace = source.index('{', start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


class HeadroomReleaseTest(unittest.TestCase):
    def test_headroom_first_conservation_and_nonempty_resume(self):
        source = (BASE/'src/main.cpp').read_text()
        pg = re.search(r'struct MmuPg\{.*?\};', source).group()
        call = re.search(r'account_switch_release\(frame\.owner,[^;]+;', source).group()
        harness = r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <map>
#include <string>
#include <iostream>
using namespace std;
#define LIGHT_TRACE(...) do {} while (0)
PG_STRUCT
struct Frame { string owner="leaf7"; int ingress=8;
 uint32_t memory=4096,reserve=0,shared=4096,headroom=0; };
struct TestMmu {
 map<string,map<int,MmuPg>> switch_pgs;
 map<string,uint64_t> switch_mmu_bytes;
 unsigned checks=0;
 void check_switch_mmu(const string& owner) {
  ++checks;
  for(auto& item:switch_pgs[owner]) {
   auto& p=item.second;
   assert(p.bytes==p.reserve_used+p.shared_used+p.headroom_used);
   if(p.bytes<=1050*1024 && p.headroom_used==0) p.xoff=false;
  }
 }
 RELEASE_FUNCTION
 void release(Frame frame) { RELEASE_CALL }
};
int main() {
 TestMmu m;
 auto& p=m.switch_pgs["leaf7"][8];
 p.bytes=1200*1024;p.reserve_used=8*1024;p.headroom_used=100*1024;
 p.shared_used=p.bytes-p.reserve_used-p.headroom_used;p.xoff=true;
 m.switch_mmu_bytes["leaf7"]=p.bytes;
 Frame f;
 m.release(f); // An old Shared-tagged packet must release Headroom first.
 assert(p.headroom_used==96*1024 && p.shared_used==1092*1024);
 for(int i=1;i<25;++i)m.release(f);
 assert(p.bytes==1100*1024 && p.headroom_used==0 && p.xoff);
 for(int i=0;i<13;++i)m.release(f);
 assert(p.bytes==1048*1024 && !p.xoff); // Resume well before empty.
 // Stale original Headroom tags must not underflow a now-empty Headroom pool.
 f.shared=0;f.headroom=4096;
 while(p.bytes)m.release(f);
 assert(p.reserve_used==0 && p.shared_used==0 && p.headroom_used==0);
 assert(m.switch_mmu_bytes["leaf7"]==0 && m.checks==300);
 // One packet can span all three aggregate pools; another PG stays unchanged.
 auto& other=m.switch_pgs["leaf7"][9];other.bytes=99;other.reserve_used=99;
 p.bytes=4096;p.headroom_used=1000;p.shared_used=2000;p.reserve_used=1096;
 m.switch_mmu_bytes["leaf7"]=4195;
 m.release(f);
 assert(p.bytes==0 && p.headroom_used==0 && p.shared_used==0 && p.reserve_used==0);
 assert(other.bytes==99 && m.switch_mmu_bytes["leaf7"]==99);
 cout << "headroom-first, nonempty XON, stale tags, mixed pools, PG isolation: PASS\n";
}
'''.replace('PG_STRUCT', pg).replace('RELEASE_FUNCTION', release_source(source)).replace('RELEASE_CALL', call)
        with tempfile.TemporaryDirectory(prefix='mmu-headroom-test-') as tmp:
            cpp = Path(tmp)/'test.cpp'
            cpp.write_text(harness)
            exe = Path(tmp)/'test'
            subprocess.run(['g++','-std=c++11','-Wall','-Wextra',str(cpp),'-o',str(exe)],check=True)
            result = subprocess.run([str(exe)],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            print(result.stdout.strip())


if __name__ == '__main__':
    unittest.main()
