"""Signal-model tests for diagnostic evidence; no guest audio or acceptance."""
import math
import unittest
from emulator_audio import similarity, verify_waveforms
from waveform_diagnostic import scaled_similarity, spectral_similarity, resample, compare_groups

def chirp():
    return tuple(math.sin(2*math.pi*(.10*i+.00013*i*i))*
                 (0.25+.75*math.sin(math.pi*i/2800)**2) for i in range(2800))

def tone(f,phase=0,n=1200):
    return tuple(math.sin(2*math.pi*f*i/4000+phase) for i in range(n))

class DiagnosticModels(unittest.TestCase):
    def test_bounded_clock_scaling_recovers_known_same_signal_without_lowering_threshold(self):
        a=chirp()
        b=resample(a,1.02)
        self.assertLess(similarity(a,b),.85)
        score,ratio,lag=scaled_similarity(a,b)
        self.assertGreaterEqual(score,.85)
        self.assertAlmostEqual(ratio,1.02,delta=.005)
        self.assertLessEqual(abs(lag),160)
        # Original acceptance is intentionally unchanged.
        with self.assertRaises(RuntimeError):
            verify_waveforms({'ordinary':(a,b),'a':(tone(440),tone(440)),
                              'b':(tone(880),tone(880))})

    def test_spectral_shape_retains_time_order_and_distinguishes_unrelated_signal(self):
        a=tone(440)+tone(880)
        b=tone(440,phase=.8)+tone(880,phase=1.4)
        other=tone(640)+tone(1200)
        reverse=tone(880)+tone(440)
        self.assertGreaterEqual(spectral_similarity(a,b)[0],.85)
        self.assertLessEqual(spectral_similarity(a,other)[0],.65)
        self.assertLessEqual(spectral_similarity(a,reverse)[0],.65)

    def test_pairs_complete_and_reject_invalid_or_missing_data(self):
        group={'ordinary':(tone(410,n=240),tone(410,n=240)),
               'a':(tone(750,n=240),tone(750,n=240)),
               'b':(tone(1100,n=240),tone(1100,n=240))}
        results=compare_groups(group)
        self.assertEqual(len(results),15)
        self.assertEqual({r['pair'] for r in results},
             {'ordinary/ordinary','a/a','b/b','a/b','a/ordinary','b/ordinary'})
        self.assertTrue(all(0<=r['raw']<=1 and 0<=r['scaled']<=1 and 0<=r['spectral']<=1 for r in results))
        with self.assertRaises(RuntimeError):compare_groups({'ordinary':group['ordinary']})
        with self.assertRaises(RuntimeError):scaled_similarity((0,)*250,tone(440))
