"""Host parsing tests only; never evidence of guest or audio execution."""
import unittest
from audio_backend_probe import guest_policy, active_players, launch_evidence, normalized_focus, native_preview_args, initial_silent_choice, default_setting_value, headful_session, notification_catalog, require_stock_media

POLICY = '''Ringer mode:
- mode (internal) = NORMAL
- mode (external) = NORMAL
- zen mode:ZEN_MODE_OFF
- ringer mode muted streams = 0x0
- STREAM_NOTIFICATION:
   Muted: false
   Muted Internally: false
   Min: 0
   Max: 7
   streamVolume:5
   Current: 2 (speaker): 5, 40000000 (default): 5
   Devices: speaker(2)
- STREAM_ALARM:
   streamVolume:7
'''
TRACK = '  AudioPlaybackConfiguration piid:51 deviceId:3 type:android.media.MediaPlayer u/pid:1000/345 state:started attr:AudioAttributes: usage=USAGE_NOTIFICATION content=CONTENT_TYPE_SONIFICATION flags=0x0 tags= bundle=null sessionId:10'

class EvidenceModels(unittest.TestCase):
    def test_guest_route_positive_and_negative(self):
        self.assertTrue(guest_policy(POLICY)['ready'])
        aliased=POLICY.replace('- STREAM_NOTIFICATION:', '- STREAM_NOTIFICATION (aliased to: STREAM_RING):')
        self.assertTrue(guest_policy(aliased)['ready'])
        self.assertEqual(guest_policy(aliased)['alias'],'ring')
        self.assertFalse(guest_policy(aliased.replace('STREAM_RING','STREAM_MUSIC'))['ready'])
        self.assertFalse(guest_policy(POLICY+'\n'+aliased)['ready'])
        for value in (POLICY.replace('NORMAL','SILENT'), POLICY.replace('streamVolume:5','streamVolume:0'), POLICY.replace('Muted: false','Muted: true'), POLICY.replace('speaker(2)\n- STREAM_ALARM','\n- STREAM_ALARM'), POLICY.replace('speaker(2)','speaker_safe(400000)'), POLICY.replace('speaker(2)','speaker(2), headphones(8)'), POLICY.replace('ZEN_MODE_OFF','ZEN_MODE_IMPORTANT_INTERRUPTIONS'), POLICY.replace('   streamVolume:5\n','')):
            self.assertFalse(guest_policy(value)['ready'])

    def test_only_live_preview_state_not_history_or_unrelated_usage(self):
        self.assertEqual(active_players(TRACK), {(51,3,1000,345,'USAGE_NOTIFICATION')})
        self.assertEqual(active_players(TRACK.replace('state:started','state:stopped')),set())
        self.assertEqual(active_players(TRACK.replace('USAGE_NOTIFICATION','USAGE_MEDIA')),set())
        self.assertEqual(active_players('  event '+TRACK.strip()),set())

    def test_effective_launch_not_shell_intent(self):
        env={'QEMU_AUDIO_DRV':'pa','PULSE_SERVER':'unix:/private/native','PULSE_SINK':'ntf_qa_audio','PULSE_COOKIE':'/private/cookie','PULSE_RUNTIME_PATH':'/private','QEMU_PA_SERVER':'unix:/private/native','QEMU_PA_SINK':'ntf_qa_audio'}
        self.assertTrue(launch_evidence(['emulator','-avd','probe','-no-window'],env,'/private')['ready'])
        self.assertTrue(launch_evidence(['qemu','-audiodev','pa,id=out','-soundhw','hda'],env,'/private')['ready'])
        for argv, other in ((['emulator','-no-audio'],env), (['qemu','-audio','none'],env), (['qemu'],{**env,'QEMU_AUDIO_DRV':'none'}), (['qemu'],{**env,'PULSE_SERVER':'unix:/tmp/another'}), (['qemu','-audio','alsa'],env), (['qemu','-audiodev','driver=none,id=x'],env), (['qemu','-audiodev','id=x,driver=alsa'],env), (['qemu','-audio=none'],env), (['qemu'],{**env,'QEMU_AUDIO_OUT_DRV':'alsa'}), (['qemu'],{**env,'QEMU_PA_SERVER':'unix:/other/native'}), (['qemu'],{**env,'QEMU_PA_SINK':'other'})):
            self.assertFalse(launch_evidence(argv,other,'/private')['ready'])

    def test_native_preview_intent_starts_uncommitted_silent_choice(self):
        args=native_preview_args()
        self.assertIn('android.intent.action.RINGTONE_PICKER',args)
        self.assertIn('com.android.soundpicker',args)
        self.assertEqual(args[args.index('android.intent.extra.ringtone.TYPE')+1],'2')
        self.assertEqual(args[args.index('android.intent.extra.ringtone.SHOW_SILENT')+1],'true')
        self.assertEqual(args[args.index('android.intent.extra.ringtone.SHOW_DEFAULT')+1],'false')
        self.assertNotIn('android.intent.extra.ringtone.EXISTING_URI',args)
        self.assertNotIn('settings',args)
        self.assertTrue(initial_silent_choice([('None','true',None),('Tone','false',None)]))
        self.assertFalse(initial_silent_choice([('Tone','true',None)]))
        self.assertFalse(initial_silent_choice([('None','true',None),('Tone','true',None)]))

    def test_headful_audio_identity_requires_real_pulse_library_and_x_session(self):
        args=('qemu-system-x86_64',[('libpulse.so.0.24.2','system')],{'DISPLAY':':99','XAUTHORITY':'/private/xauth'},':99','/private/xauth')
        self.assertTrue(headful_session(*args))
        self.assertFalse(headful_session('qemu-system-x86_64-headless',*args[1:]))
        self.assertFalse(headful_session(args[0],[],*args[2:]))
        self.assertFalse(headful_session(args[0],[('libpulsecommon-16.1.so','system')],*args[2:]))
        self.assertFalse(headful_session(args[0],args[1],{'DISPLAY':':1','XAUTHORITY':'/private/xauth'},*args[3:]))

    def test_exact_focus_normalizes_shorthand_and_rejects_conflict(self):
        actual='  mCurrentFocus=Window{f1 u0 com.android.soundpicker/.RingtonePickerActivity}'
        self.assertEqual(normalized_focus(actual),'com.android.soundpicker/com.android.soundpicker.RingtonePickerActivity')
        self.assertIsNone(normalized_focus(actual.replace('u0','u10')))
        self.assertIsNone(normalized_focus(actual+'\n  mCurrentFocus=Window{f2 u0 com.android.settings/.Settings}'))

    def test_default_is_opaque_readback_not_intent_uri(self):
        for value in ('null','content://media/internal/audio/media/9?title=Tone%20Name&canonical=1','file:///product/media/audio/notifications/Default.ogg','android.resource://com.android.soundpicker/17'):
            self.assertEqual(default_setting_value(value+'\n'),value)
        for invalid in ('','\n','abc\nother\n','abc\x00\n','Permission denial: read failed\n','Error: read failed\n','x'*2049+'\n'):
            self.assertIsNone(default_setting_value(invalid))

    def test_actual_notification_catalog_count_requires_unique_numeric_rows(self):
        self.assertEqual(notification_catalog('Row: 0 _id=17, is_notification=1\nRow: 1 _id=18, is_notification=1\n'),2)
        self.assertEqual(notification_catalog('No result found.\n'),0)
        for invalid in ('','Permission Denial: query','Row: 0 _id=17, is_notification=0\n','Row: 0 _id=17, is_notification=1\nRow: 1 _id=17, is_notification=1\n','Row: 0 _id=17, is_notification=1\nRow: 2 _id=18, is_notification=1\n','Row: 0 _id=17, is_notification=1\nother\n'):
            self.assertIsNone(notification_catalog(invalid))

    def test_catalog_recovery_only_for_measured_insufficient_rows(self):
        from unittest.mock import Mock, patch
        device=Mock()
        with patch('audio_backend_probe.wait_stock_catalog',return_value=2):
            require_stock_media(device)
        device.adb.assert_not_called()
        with patch('audio_backend_probe.wait_stock_catalog',return_value=None):
            with self.assertRaises(RuntimeError):require_stock_media(device)
        device.adb.assert_not_called()

    def test_catalog_recovery_one_reboot_then_exact_fresh_read(self):
        from unittest.mock import Mock, patch, call
        for post in (2,0,None):
            device=Mock()
            boots=iter(('11111111-1111-1111-1111-111111111111','22222222-2222-2222-2222-222222222222'))
            props={'sys.boot_completed':'1','ro.kernel.qemu':'1','ro.build.version.sdk':'33','ro.product.cpu.abi':'x86_64','ro.build.type':'userdebug','ro.build.id':'TE1A.220922.034','ro.build.version.incremental':'10940250','persist.sys.locale':'en-US'}
            def shell(*args,**kw):
                if args[0]=='cat':return next(boots)+'\n'
                if args[0]=='getprop':return props.get(args[1],'')+'\n'
                return ''
            device.shell.side_effect=shell
            with patch('audio_backend_probe.wait_stock_catalog',side_effect=[0,post]) as ready, patch('audio_backend_probe.note'):
                if post==2:require_stock_media(device)
                else:
                    with self.assertRaises(RuntimeError):require_stock_media(device)
            device.adb.assert_called_once_with('reboot')
            self.assertEqual(ready.call_args_list,[call(device,45),call(device,60)])

    def test_catalog_recovery_stops_if_new_boot_not_observed(self):
        from unittest.mock import Mock, patch
        device=Mock()
        device.shell.return_value='11111111-1111-1111-1111-111111111111\n'
        with patch('audio_backend_probe.wait_stock_catalog',return_value=0) as ready, patch('audio_backend_probe.time.monotonic',side_effect=[0,0,111]), patch('audio_backend_probe.time.sleep'), patch('audio_backend_probe.note'):
            with self.assertRaises(RuntimeError):require_stock_media(device)
        device.adb.assert_called_once_with('reboot')
        ready.assert_called_once_with(device,45)

class RealDeliveryPreflightModels(unittest.TestCase):
    def test_requires_exact_guest_and_rechecks_after_catalog(self):
        from unittest.mock import Mock, patch
        from audio_backend_probe import delivery_preflight
        device=Mock()
        props={'ro.kernel.qemu':'1','ro.build.version.sdk':'33','ro.product.cpu.abi':'x86_64',
               'ro.build.type':'userdebug','ro.build.id':'TE1A.220922.034',
               'ro.build.version.incremental':'10940250','persist.sys.locale':'en-US'}
        device.shell.side_effect=lambda *a,**kw: props.get(a[1],'') if a[0]=='getprop' else ''
        device.audio.return_value=POLICY
        for clients,policy,default,ok in ((1,POLICY,'content://media/internal/audio/media/9',True),
                                          (0,POLICY,'content://media/internal/audio/media/9',False),
                                          (1,POLICY.replace('NORMAL','SILENT'),'content://media/internal/audio/media/9',False),
                                          (1,POLICY,'null',False)):
            device.audio.return_value=policy
            def shell(*a,**kw):
                if a[0]=='getprop':return props.get(a[1],'')
                if a[0]=='settings':return default
                return ''
            device.shell.side_effect=shell
            output=Mock()
            rows=[{'properties':{'application.process.id':'123'}}]*clients
            with patch('audio_backend_probe.NativePreviewDevice',return_value=device), \
                 patch('audio_backend_probe.require_stock_media') as catalog, \
                 patch('audio_backend_probe.PulseOutput',return_value=output), \
                 patch('audio_backend_probe.inspect_launch') as launch, \
                 patch('audio_backend_probe.pulse_list',return_value=rows), \
                 patch('audio_backend_probe.emulator_process',return_value=True), \
                 patch('audio_backend_probe.note'):
                if ok:
                    delivery_preflight('emulator-5560')
                    catalog.assert_called_once_with(device)
                    launch.assert_called_once_with(output)
                else:
                    with self.assertRaises(RuntimeError):delivery_preflight('emulator-5560')
        props['ro.build.version.incremental']='other'
        with patch('audio_backend_probe.NativePreviewDevice',return_value=device), \
             patch('audio_backend_probe.require_stock_media') as catalog:
            with self.assertRaises(RuntimeError):delivery_preflight('emulator-5560')
            catalog.assert_not_called()

    def test_never_runs_catalog_reboot_on_installed_app(self):
        from unittest.mock import Mock, patch
        from audio_backend_probe import delivery_preflight
        device=Mock()
        props={'ro.kernel.qemu':'1','ro.build.version.sdk':'33','ro.product.cpu.abi':'x86_64',
               'ro.build.type':'userdebug','ro.build.id':'TE1A.220922.034',
               'ro.build.version.incremental':'10940250','persist.sys.locale':'en-US'}
        device.shell.side_effect=lambda *a,**kw: props.get(a[1],'') if a[0]=='getprop' else 'package:io.github.abr797.pulse'
        with patch('audio_backend_probe.NativePreviewDevice',return_value=device), \
             patch('audio_backend_probe.require_stock_media') as catalog:
            with self.assertRaises(RuntimeError):delivery_preflight('emulator-5560')
            catalog.assert_not_called()

    def test_full_capture_publication_counter_cannot_ignore_late_extra_publish(self):
        from unittest.mock import Mock
        from predecessor_audio import capture_delivery
        for after in ({'101':3,'102':6},{'101':3,'102':7},{'101':4,'102':6}):
            ux=Mock()
            ux.control.side_effect=[{'publishes':{'101':3,'102':5}},{'publishes':after}]
            output=Mock()
            action=Mock()
            def capture(fn,label,*,silent,native_observer):
                fn()
                if native_observer is not None:
                    native_observer('native PCM model')
                return 'waveform'
            output.capture.side_effect=capture
            observer=Mock()
            if after=={'101':3,'102':6}:
                self.assertEqual(capture_delivery(ux,output,action,'tone',silent=False,native_observer=observer),'waveform')
            else:
                with self.assertRaises(RuntimeError):
                    capture_delivery(ux,output,action,'tone',silent=False,native_observer=observer)
            action.assert_called_once_with()
            observer.assert_called_once_with('native PCM model')
