"""Synthetic host models only; no Android or audio-output PASS."""
import array
import math
import unittest
from emulator_audio import extract_tone, verify_waveforms, verify_silence, RATE, PCM_BYTES


def pcm(freq=None, *, phase=0, amplitude=4000, duration=.55, lead=2.0, tail=2.0):
    n=lambda seconds: int(RATE*seconds)
    tone=[] if freq is None else [int(amplitude*math.sin(2*math.pi*freq*i/RATE+phase)*min(1,i/300,(n(duration)-i)/300)) for i in range(n(duration))]
    return array.array('h', [0]*n(lead)+tone+[0]*n(tail)).tobytes(), n(lead)*PCM_BYTES


class AudioModels(unittest.TestCase):
    def test_quiet_prefix_and_tail_real_burst_required(self):
        raw,offset=pcm(440)
        tone=extract_tone(raw,offset)
        self.assertGreater(len(tone),100)
        raw,offset=pcm(None)
        with self.assertRaises(RuntimeError): extract_tone(raw,offset)
        verify_silence(raw,offset)
        raw,offset=pcm(440,lead=.1)
        with self.assertRaises(RuntimeError): extract_tone(raw,offset)
        raw,offset=pcm(440,tail=.1)
        with self.assertRaises(RuntimeError): extract_tone(raw,offset)
        raw,offset=pcm(440,lead=16)
        with self.assertRaises(RuntimeError):extract_tone(raw,2*RATE*PCM_BYTES)
        raw,offset=pcm(440)
        with self.assertRaises(RuntimeError): verify_silence(raw,offset)

    def test_distinct_repeated_waveforms_not_just_nonzero(self):
        def sound(f,**kw): return extract_tone(*pcm(f,**kw))
        a=(sound(440),sound(440,amplitude=3300,phase=.3))
        b=(sound(660),sound(660,amplitude=3500,phase=.1))
        ordinary=(sound(880),sound(880,amplitude=3000,phase=.2))
        verify_waveforms({'a':a,'b':b,'ordinary':ordinary})
        for bad in ({'a':a,'b':a,'ordinary':ordinary}, {'a':(a[0],b[1]),'b':b,'ordinary':ordinary},
                    {'a':a,'b':b,'ordinary':b}, {'a':a,'b':b}):
            with self.assertRaises(RuntimeError):verify_waveforms(bad)

    def test_only_exact_emulator_output_inputs(self):
        from emulator_audio import PulseOutput
        from unittest.mock import patch
        obj=object.__new__(PulseOutput)
        obj.sink=17;obj.emulator_pid=123
        good={'sink':17,'mute':False,'properties':{'application.process.id':'123'}}
        for rows,expected in (([],False),([good],True)):
            with patch('emulator_audio.pulse_list',return_value=rows), patch('emulator_audio.emulator_process',return_value=True):
                self.assertEqual(obj.playback(),expected)
        for row in ({**good,'sink':18},{**good,'mute':True},{**good,'mute':None},good):
            with patch('emulator_audio.pulse_list',return_value=[row]), patch('emulator_audio.emulator_process',return_value=row is not good):
                with self.assertRaises(RuntimeError):obj.playback()

    def test_contaminated_capture_rejected(self):
        raw,offset=pcm(440)
        for pos in (RATE//2,len(raw)//PCM_BYTES-RATE//2):
            data=array.array('h');data.frombytes(raw);data[pos]=6000
            with self.assertRaises(RuntimeError):extract_tone(data.tobytes(),offset)

    def test_exact_pactl_topology_and_monitor_shape(self):
        from emulator_audio import topology, SINK, MONITOR
        sink={'name':SINK,'monitor_source':MONITOR,'index':1,'mute':False,'sample_specification':'s16le 2ch 48000Hz'}
        source={'name':MONITOR,'monitor_source':SINK,'index':2,'mute':False,'sample_specification':'s16le 2ch 48000Hz'}
        self.assertEqual(topology([sink],[source]),(1,2))
        for sinks,sources in (([sink,sink],[source]),([sink],[{**source,'monitor_source':'other'}]),
                              ([{**sink,'monitor_source':'other'}],[source]),([sink],[{**source,'mute':True}]),
                              ([sink],[{**source,'sample_specification':'s16le 2ch 44100Hz'}])):
            with self.assertRaises(RuntimeError):topology(sinks,sources)
