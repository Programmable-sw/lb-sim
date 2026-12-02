import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/n-mrc'))
from run_remote_sync import category, probability, feedback_context

class TestSync(unittest.TestCase):
    def test_freshness_and_actual_queue_separation(self):
        c=dict(fresh=1,wire_q=500000,remote_q=0,hot_start_ps=20,remote_generated_ps=10)
        self.assertEqual(category(c),'A_stale_low')
        self.assertEqual(category(dict(c,fresh=0)),'C_expired')
        self.assertEqual(category(dict(c,remote_q=.03)),'B_known_hot')
        self.assertEqual(category(dict(c,wire_q=0)),'healthy_now')
        self.assertEqual(category(dict(c,remote_generated_ps=21)),'low_current_sample')
    def test_probability_not_single_random_choice(self):
        cs={s:dict(level=1,available=1) for s in range(8)}
        self.assertEqual(probability(cs,0),.125)
        cs[0]['level']=2;self.assertEqual(probability(cs,0),0)
    def test_no_unrelated_feedback_on_non_ack(self):
        fb=dict(time_ps=10,psn=20)
        self.assertEqual(feedback_context(dict(call='send',ts_ps=10,bytePSN=20),fb),{})
        self.assertEqual(feedback_context(dict(call='ack',ts_ps=11,bytePSN=20),fb),{})
        self.assertEqual(feedback_context(dict(call='ack',ts_ps=10,bytePSN=20),fb),fb)

if __name__=='__main__':unittest.main()
