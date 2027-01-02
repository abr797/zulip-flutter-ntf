"""Host parsing tests only; never evidence of guest or audio execution."""
import unittest
from audio_backend_probe import guest_policy, active_players, launch_evidence, exact_settings_row, normalized_focus
import xml.etree.ElementTree as ET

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

    def test_settings_target_must_be_unique_and_enabled(self):
        tree=ET.fromstring('''<hierarchy><node package="com.android.settings" enabled="true" clickable="true" bounds="[0,0][100,80]"><node package="com.android.settings" enabled="true" text="Default notification sound" bounds="[10,10][80,40]"/></node></hierarchy>''')
        nodes=list(tree.iter('node'))
        self.assertIs(exact_settings_row(nodes),nodes[0])
        nodes[0].set('enabled','false')
        self.assertIsNone(exact_settings_row(nodes))
        nodes[0].set('enabled','true'); nodes[1].set('package','other')
        self.assertIsNone(exact_settings_row(nodes))

    def test_exact_focus_normalizes_shorthand_and_rejects_conflict(self):
        actual='  mCurrentFocus=Window{f1 u0 com.android.soundpicker/.RingtonePickerActivity}'
        self.assertEqual(normalized_focus(actual),'com.android.soundpicker/com.android.soundpicker.RingtonePickerActivity')
        self.assertIsNone(normalized_focus(actual.replace('u0','u10')))
        self.assertIsNone(normalized_focus(actual+'\n  mCurrentFocus=Window{f2 u0 com.android.settings/.Settings}'))
