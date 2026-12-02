import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from run_final_sync_a2a import validate_metadata

class Validity(unittest.TestCase):
    def good(self):
        return dict(ConflictConfig=dict(mode='HG',endpoint='mrc',cc='nscc',controls='stable',monitor=1),
            GlbQualityConfig=dict(profile='legacy',thresholds='0.05/0.1/0.2',queue_reference_bytes=0),
            GlbFeedbackConfig=dict(gcn_min_ps=100000000,remote_lease_ps=120000000,lease_clock='generated_at',local_sample_ps=1000000,util_window_ps=30000000))
    def test_config_and_mapping(self):
        bg={'65025':dict(spine=0,index=3)}
        validate_metadata(self.good(),'HG',100,120,bg,bg)
        with self.assertRaises(AssertionError):validate_metadata(self.good(),'HG',100,120,bg,{'65025':dict(spine=1,index=4)})
        bad=self.good();bad['ConflictConfig']['cc']='dctcp_variant'
        with self.assertRaises(AssertionError):validate_metadata(bad,'HG',100,120,bg,bg)
        bad=self.good();bad['GlbQualityConfig']['profile']='calibrated'
        with self.assertRaises(AssertionError):validate_metadata(bad,'HG',100,120,bg,bg)

if __name__=='__main__':unittest.main()
