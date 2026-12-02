import sys,unittest,tempfile,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from analyze_remote_sync import same_episode_stale, linked_wait, is_complete, matching_adoption, replacement_probability_bounds

class TestAttribution(unittest.TestCase):
    def test_stale_score_must_change_quantized_selection_not_just_queue(self):
        self.assertEqual(replacement_probability_bounds(2,2,.125),(.125,.125))
        self.assertEqual(replacement_probability_bounds(1,2,.125),(0.,0.))
        self.assertEqual(replacement_probability_bounds(2,3,.05),(0.,0.))
    def test_in_progress_archive_is_not_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);self.assertFalse(is_complete(p))
            (p/'manifest.json').write_text(json.dumps(dict(completed=False)))
            self.assertFalse(is_complete(p))
            (p/'manifest.json').write_text(json.dumps(dict(completed=True)))
            self.assertTrue(is_complete(p))
    def test_current_episode_and_send_must_follow_skip(self):
        fb=dict(category='A_stale_low',send_ps=50,lookup_ps=60,remapped=True,healthy_ev=True,hot=True,
            profile=dict(hot_start_ps=20),skip=dict(time_ps=40,origin=dict(time_ps=30,stable=0,actual=0)))
        self.assertTrue(same_episode_stale(fb))
        self.assertFalse(same_episode_stale(dict(fb,send_ps=35)))
        self.assertFalse(same_episode_stale(dict(fb,profile=dict(hot_start_ps=45))))
        self.assertFalse(same_episode_stale(dict(fb,skip=dict(time_ps=40,origin=dict(time_ps=10,stable=0,actual=0)))))
        self.assertFalse(same_episode_stale(dict(fb,remapped=False)))
        self.assertFalse(same_episode_stale(dict(fb,healthy_ev=False)))
    def test_adoption_is_accepted_same_version_and_same_episode(self):
        x=dict(time_ps=40,profile=dict(remote_version=3,remote_generated_ps=30))
        arrival=dict(accepted=8,version=3,received_ps=35)
        self.assertTrue(matching_adoption(x,arrival,20,50))
        self.assertFalse(matching_adoption(x,dict(arrival,accepted=0),20,50))
        self.assertFalse(matching_adoption(x,dict(arrival,version=2),20,50))
        self.assertFalse(matching_adoption(x,arrival,20,39))
    def test_recovered_window_no_longer_attributed_to_old_cut(self):
        seg=dict(start_ps=30,end_ps=50,state=dict(cwnd_before=50),last_cut=dict(ts_ps=20,cwnd_before=100,
            feedback=dict(remapped=True,hot=True,healthy_ev=True)))
        self.assertTrue(linked_wait(seg))
        self.assertFalse(linked_wait(dict(seg,state=dict(cwnd_before=101))))
        self.assertFalse(linked_wait(dict(seg,state=dict(cwnd_before=50,cwnd_after=101))))
        self.assertFalse(linked_wait(dict(seg,last_cut=dict(ts_ps=20,cwnd_before=100,feedback={}))))

if __name__=='__main__':unittest.main()
