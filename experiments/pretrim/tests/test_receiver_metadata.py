import pathlib,subprocess,tempfile,unittest
BASE=pathlib.Path(__file__).resolve().parents[1]
class ReceiverMetadataTests(unittest.TestCase):
 def test_nic_isolation_sharing_and_accounting(self):
  body=r'''
RxMetadataBudgets budgets(2,true);
UnorderedRxWindow a(budgets.for_nic(0)),same_nic(budgets.for_nic(0)),other(budgets.for_nic(1));
assert(a.accept_data(1)==RxResult::OUT_OF_ORDER);
assert(same_nic.accept_data(1)==RxResult::OUT_OF_ORDER);
assert(a.accept_data(2)==RxResult::RESOURCE_OVERFLOW);
assert(other.accept_data(1)==RxResult::OUT_OF_ORDER);
assert(budgets.used()==3 && budgets.nic_used(0)==2 && budgets.nic_used(1)==1);
assert(a.accept_data(0)==RxResult::CONTIGUOUS);
assert(budgets.used()==2 && budgets.nic_used(0)==1);
assert(a.accept_data(3)==RxResult::OUT_OF_ORDER);
assert(budgets.used()==3);
assert(a.accept_data(2)==RxResult::CONTIGUOUS);
assert(same_nic.accept_data(0)==RxResult::CONTIGUOUS);
assert(other.accept_data(0)==RxResult::CONTIGUOUS);
assert(budgets.used()==0);
RxPayloadCapacity payload(1);
assert(other.accept_data(3,&payload,2)==RxResult::CAPACITY_OVERFLOW);
assert(budgets.used()==0 && budgets.nic_used(1)==0);
assert(budgets.per_nic() && budgets.capacity()==2 && budgets.total_capacity(128)==256);
'''
  self.compile_run(body)
 def test_explicit_legacy_global_scope(self):
  self.compile_run(r'''
RxMetadataBudgets budgets(2,false);
UnorderedRxWindow a(budgets.for_nic(0)),b(budgets.for_nic(1));
assert(a.accept_data(1)==RxResult::OUT_OF_ORDER);
assert(a.accept_data(2)==RxResult::OUT_OF_ORDER);
assert(b.accept_data(1)==RxResult::RESOURCE_OVERFLOW);
assert(budgets.used()==2 && !budgets.per_nic() && budgets.total_capacity(128)==2);
assert(a.accept_data(0)==RxResult::CONTIGUOUS);
assert(budgets.used()==0 && b.accept_data(1)==RxResult::OUT_OF_ORDER);
''')
 def compile_run(self,body):
  source='#include "receiver_metadata.h"\n#include "unordered_transport.h"\n#include <cassert>\nusing namespace pretrim;\nint main(){'+body+'}'
  with tempfile.TemporaryDirectory() as tmp:
   exe=tmp+'/test';p=subprocess.run(['g++','-std=c++11','-O2','-I'+str(BASE/'src'),'-x','c++','-','-o',exe],input=source,text=True,capture_output=True)
   self.assertEqual(p.returncode,0,p.stderr)
   p=subprocess.run([exe],capture_output=True,text=True);self.assertEqual(p.returncode,0,p.stderr)
