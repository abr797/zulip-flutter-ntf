"""Synthetic signal models for the diagnostic, not native playback evidence."""
import array
import math
import unittest
from emulator_audio import RATE, extract_tone, extract_native_tone, decimate_tone, similarity
from native_waveform_diagnostic import burst_summary, compare_native_groups, native_correlation, native_spectrum, native_low_band, ordered_similarity
from test_emulator_audio import pcm


def tone(freq, n=4800, phase=0):
    return tuple(round(3000*math.sin(2*math.pi*freq*i/RATE+phase)) for i in range(n))


class NativeWaveformModels(unittest.TestCase):
    def test_native_burst_is_same_validated_pcm_as_original_gate(self):
        raw,offset=pcm(440)
        native=extract_native_tone(raw,offset)
        self.assertEqual(len(native),12*len(extract_tone(raw,offset)))
        self.assertEqual(decimate_tone(native),extract_tone(raw,offset))
        raw_a=array.array('h');raw_a.frombytes(raw)
        self.assertEqual(native,raw_a[offset//2:offset//2+len(native)])
        for bad in (pcm(None),pcm(440,lead=.1),pcm(440,tail=.1)):
            with self.assertRaises(RuntimeError): extract_native_tone(*bad)

    def test_native_ordered_spectrum_exposes_box_filter_blind_band(self):
        a=tone(4000);b=tone(8000)
        low=tone(440)
        a=tuple(x+y for x,y in zip(a,low));b=tuple(x+y for x,y in zip(b,low))
        self.assertGreater(similarity(decimate_tone(a),decimate_tone(b)),.99)
        sa,sb=native_spectrum(a),native_spectrum(b)
        self.assertLess(ordered_similarity(sa,sb)[0],.65)
        self.assertGreater(ordered_similarity(native_low_band(sa),native_low_band(sb))[0],.99)
        self.assertGreater(ordered_similarity(native_spectrum(a),native_spectrum(a))[0],.99)

    def test_full_rate_lag_includes_all_unmatched_energy(self):
        a=tuple(round(1000*math.sin(.001*i*i)) for i in range(4800))
        b=(0,)*217+a+(0,)*300
        score,lag=native_correlation(a,b)
        self.assertGreater(score,.99)
        self.assertEqual(lag,217)
        score,_=native_correlation(a,b+tuple(x*8 for x in a))
        self.assertLess(score,.2)

    def test_exact_zero_gap_and_low_energy_frames(self):
        a=tone(440,1920)+(0,)*1920+tone(440,1920)
        s=burst_summary(a)
        self.assertEqual(s['samples'],5760)
        self.assertEqual(s['rms_quiet_frames'],2)
        self.assertGreaterEqual(s['longest_exact_zero_samples'],1920)
        self.assertEqual(s['active_frames'],4)

    def test_all_pairs_and_invalid_group(self):
        a=tone(440);b=tone(900);c=tone(2800)
        groups={'ordinary':(a,a),'a':(b,b),'b':(c,c)}
        low={k:tuple(decimate_tone(w) for w in v) for k,v in groups.items()}
        result=compare_native_groups(groups,low)
        self.assertEqual(len(result),15)
        self.assertTrue(all(x['native_raw']>=.99 and x['native_ordered']>=.99 for x in result if x['pair'].split('/')[0]==x['pair'].split('/')[1]))
        self.assertTrue(all('decimated_ordered' in row and 'native_low_ordered' in row for row in result))
        with self.assertRaises(RuntimeError): compare_native_groups({'a':(a,b)})
        mismatched={**low,'a':low['b']}  # same lengths but wrong actual burst
        with self.assertRaises(RuntimeError):compare_native_groups(groups,mismatched)
