"""Host parsing tests only; never evidence of guest or audio execution."""
import unittest
from audio_backend_probe import guest_policy, active_players, launch_evidence, normalized_focus, native_preview_args, initial_silent_choice, default_setting_value, headful_session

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
