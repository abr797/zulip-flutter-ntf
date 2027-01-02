"""Host-only checks of capability verdicts, not Android or audio evidence."""
import unittest
from unittest.mock import patch

from test_emulator_audio import pcm
from emulator_audio import extract_tone
from audio_backend_probe import preview_repeat_metrics, repeat_preview, native_preview_once, guest_policy, SYSTEM_COMPONENT, settled_preview_baseline, baseline_matches
from test_audio_backend_probe import POLICY, TRACK


class PreviewRepeatModels(unittest.TestCase):
    @patch('audio_backend_probe.note')
    def test_exact_two_distinct_repeated_bursts(self, _note):
        def sound(f, **kw): return extract_tone(*pcm(f, **kw))
        a = (sound(440), sound(440, phase=.3, amplitude=3300))
        b = (sound(660), sound(660, phase=.1, amplitude=3500))
        metrics = preview_repeat_metrics({'a': a, 'b': b})
        self.assertGreaterEqual(metrics['a'], .85)
        self.assertGreaterEqual(metrics['b'], .85)
        self.assertLessEqual(metrics['a/b'], .65)
        for groups in ({'a':a,'b':a}, {'a':(a[0],b[1]),'b':b},
                       {'a':a}, {'a':a,'b':b[:1]}, {'a':a,'b':(b[0],None)}):
            with self.assertRaises(RuntimeError): preview_repeat_metrics(groups)

    @patch('audio_backend_probe.note')
    def test_repeat_path_uses_exact_same_and_distinct_native_choices(self, _note):
        waves = [object() for _ in range(4)]
        receipts = [('A', waves[0]), ('A', waves[1]), ('B', waves[2]), ('B', waves[3])]
        with patch('audio_backend_probe.prepare_preview', return_value=('device','monitor','baseline')), \
             patch('audio_backend_probe.native_preview_once', side_effect=receipts) as preview, \
             patch('audio_backend_probe.preview_repeat_metrics', return_value={'a':1,'b':1,'a/b':0}) as verify:
            repeat_preview('emulator-5560')
            self.assertEqual([(c.args[3],c.args[4]) for c in preview.call_args_list],
                             [(set(),None),(set(),'A'),({'A'},None),({'A'},'B')])
            verify.assert_called_once_with({'a':tuple(waves[:2]),'b':tuple(waves[2:])})
        for bad in ([('A',waves[0]), ('B',waves[1])],
                    [('A',waves[0]), ('A',waves[1]), ('A',waves[2])]):
            with patch('audio_backend_probe.prepare_preview',return_value=('device','monitor','baseline')), \
                 patch('audio_backend_probe.native_preview_once',side_effect=bad), \
                 patch('audio_backend_probe.preview_repeat_metrics') as verify:
                with self.assertRaises(RuntimeError):repeat_preview('emulator-5560')
                verify.assert_not_called()


class NativePreviewModels(unittest.TestCase):
    def test_quiet_tap_checked_cancel_and_frozen_baseline(self):
        from unittest.mock import Mock
        prior='com.android.launcher3/com.android.launcher3.Launcher'
        initial_default='content://media/internal/audio/media/9'
        baseline=(prior,guest_policy(POLICY),initial_default)
        for failure in (None,'back-noop','back-wrong-focus','changed-default','changed-pre-policy'):
            with self.subTest(failure=failure):
                state={'focus':prior,'selected':False,'playing':False,'default':initial_default}
                events=[]; device=Mock(); output=Mock()
                def open_picker():events.append('open');state['focus']=SYSTEM_COMPONENT
                def tap(_):events.append('tap');state['selected']=True;state['playing']=True
                def shell(*args):
                    if args[0]=='settings':return state['default']
                    if args==('input','keyevent','KEYCODE_BACK'):
                        events.append('back')
                        if failure=='back-wrong-focus':state['focus']='other/other.Window'
                        elif failure!='back-noop':state['focus']=prior
                        if failure=='changed-default':state['default']='unapproved'
                def audio():
                    value=POLICY if failure!='changed-pre-policy' else POLICY.replace('streamVolume:5','streamVolume:4')
                    return value+('\n'+TRACK if state['playing'] else '')
                def observe(*_):
                    if state['selected']:
                        events.append('checked')
                        return SYSTEM_COMPONENT,None,[('None','false',None),('Tone','true',object())],['view']
                    return SYSTEM_COMPONENT,('Tone','false',object()),[('None','true',None),('Tone','false',object())],['view']
                def capture(fn,label,*,silent=False):
                    events.append(label);fn()
                    state['playing']=False
                    return None if silent else 'captured wave'
                device.focused_component.side_effect=lambda:state['focus']
                device.open_picker.side_effect=open_picker;device.tap.side_effect=tap
                device.shell.side_effect=shell;device.audio.side_effect=audio
                device.process_names.return_value={345:'com.android.soundpicker'}
                device.bounds.return_value=(1,2,3,4)
                output.capture.side_effect=capture
                with patch('audio_backend_probe.note'), patch('audio_backend_probe.observe',side_effect=observe), patch('audio_backend_probe.time.sleep'):
                    if failure:
                        with self.assertRaises(RuntimeError):native_preview_once(device,output,baseline,set(),None)
                        if failure=='changed-pre-policy':self.assertEqual(events,[])
                    else:
                        self.assertEqual(native_preview_once(device,output,baseline,set(),None),('Tone','captured wave'))
                        self.assertEqual(events,['open','settings-quiet','settings-preview','tap','checked','back'])


class ReadinessModels(unittest.TestCase):
    @patch('audio_backend_probe.note')
    def test_waits_for_non_null_same_full_baseline_and_idle(self,_note):
        from unittest.mock import Mock
        focus='com.android.launcher3/com.android.launcher3.Launcher'
        policy=guest_policy(POLICY)
        a=(focus,policy,'content://media/internal/audio/media/9')
        b=(focus,policy,'content://media/internal/audio/media/10')
        device=Mock();device.audio.return_value=POLICY
        # The observed positive catalog can initially have an unset default;
        # neither null, flickering values nor a single non-null read is readiness.
        sequence=[(focus,policy,'null'),a,a,b,b,b]
        with patch('audio_backend_probe.preview_baseline',side_effect=sequence) as read, \
             patch('audio_backend_probe.time.monotonic',side_effect=range(30)), \
             patch('audio_backend_probe.time.sleep'):
            self.assertEqual(settled_preview_baseline(device),b)
            self.assertEqual(read.call_count,6)
        for not_ready in ((focus,policy,'null'),(None,policy,a[2]),(focus,dict(policy,ready=False),a[2])):
            with patch('audio_backend_probe.preview_baseline',return_value=not_ready), \
                 patch('audio_backend_probe.time.monotonic',side_effect=range(100)), \
                 patch('audio_backend_probe.time.sleep'):
                with self.assertRaises(RuntimeError):settled_preview_baseline(device,seconds=4)
        device.audio.return_value=POLICY+'\n'+TRACK
        with patch('audio_backend_probe.preview_baseline',return_value=a), \
             patch('audio_backend_probe.time.monotonic',side_effect=range(100)), \
             patch('audio_backend_probe.time.sleep'):
            with self.assertRaises(RuntimeError):settled_preview_baseline(device,seconds=4)

    def test_readback_diagnostic_is_only_component_equality(self):
        before=('opaque-focus',{'ready':True},'opaque-default')
        self.assertEqual(baseline_matches(before,before),{'focus':True,'policy':True,'default':True})
        self.assertEqual(baseline_matches(before,('opaque-focus',{'ready':True},'other')),
                         {'focus':True,'policy':True,'default':False})


class PrivateSocketModels(unittest.TestCase):
    def test_exact_live_owned_unix_listener(self):
        import os
        from pathlib import Path
        import socket
        import tempfile
        from private_pipewire import owns_listener
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'native'
            try:
                server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
            except PermissionError:
                if os.environ.get('GITHUB_ACTIONS')=='true':raise
                self.skipTest('Local sandbox does not permit actual UNIX sockets; mandatory on hosted runner')
            with server:
                server.bind(str(path))
                self.assertFalse(owns_listener(path,os.getpid()))
                server.listen(1)
                self.assertTrue(owns_listener(path,os.getpid()))
                self.assertFalse(owns_listener(path,99999999))
                self.assertFalse(owns_listener(path.with_name('other'),os.getpid()))
            self.assertFalse(owns_listener(path,os.getpid()))

    def test_actual_bash_job_lifetime_including_stopped_child(self):
        from pathlib import Path
        import subprocess
        helper=Path(__file__).with_name('private_audio_child.sh')
        script="""set -euo pipefail
source "$1"
sleep 30 & p=$!
trap 'kill -KILL "$p" 2>/dev/null || true; wait "$p" 2>/dev/null || true' EXIT
audio_child_active "$p"
kill -STOP "$p"
sleep .1
audio_child_active "$p"
kill -KILL "$p"
wait "$p" 2>/dev/null || true
trap - EXIT
if audio_child_active "$p"; then exit 1; fi
if kill -0 "$p" 2>/dev/null; then exit 1; fi
"""
        subprocess.run(['bash','-c',script,'_',str(helper)],check=True,timeout=5,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

    def test_exact_pactl_server_identity(self):
        from private_pipewire import pipewire_server
        info='Server String: unix:/private/native\nServer Name: PulseAudio (on PipeWire 1.0.5)\n'
        self.assertTrue(pipewire_server(info,'unix:/private/native'))
        for bad in (info.replace('PipeWire 1.0.5','PulseAudio 17.0'),
                    info.replace('/private/native','/other/native'),info+info,
                    info.replace('Server Name:','Name:')):
            self.assertFalse(pipewire_server(bad,'unix:/private/native'))


if __name__ == '__main__':
    unittest.main()
