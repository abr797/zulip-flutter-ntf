"""Host caller models of the real OS resolver fault; not Android results."""
import shlex
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
from personal_sound_settings_failure import (CHANNEL_ACTION, APP_ACTION, CHANNEL_COMPONENT,
    APP_COMPONENT, settings_baseline, disable_target, restore_settings, settings_failure_case)
from personal_sound_routing import APP, personal_case_checks
from test_personal_cases import poll
from test_personal_sound_evidence import OWNER, A, B, pref, TONE, DEFAULT

BASE={A:pref(A,TONE,lock='20'),B:pref(B,DEFAULT)}
PEER='b'*64

class SettingsModel:
    def __init__(self, defect=None):
        self.defect=defect
        self.disabled=set()
        self.enabled=set()
        self.page='rules'
        self.prefs=BASE.copy()
        self.deliveries=[]
        self.operations=[]
        self.status=None
    def adb(self,*args):
        if args == ('shell','getprop','ro.build.version.sdk'): return '33\n'
        if args == ('shell','getprop','ro.kernel.qemu'): return '1\n'
        if args == ('shell','dumpsys','package','com.android.settings'):
            report='Packages:\n  Package [com.android.settings]:\n    User 0: installed=true hidden=false enabled=0\n'
            for name,components in [('disabledComponents',self.disabled),('enabledComponents',self.enabled)]:
                if components:
                    report+='      '+name+':\n'+''.join('        '+c.split('/')[1].replace('.', 'com.android.settings.',1)+'\n' for c in sorted(components))
            return report
        if args[:4]==('shell','cmd','package','query-activities'):
            action=args[-1];component={CHANNEL_ACTION:CHANNEL_COMPONENT,APP_ACTION:APP_COMPONENT}[action]
            if component in self.disabled: return 'No activities found'
            return component+('\nunknown/.Activity' if self.defect=='ambiguous' else '')
        if args[:4]==('shell','cmd','package','resolve-activity'):
            action=args[-1];component={CHANNEL_ACTION:CHANNEL_COMPONENT,APP_ACTION:APP_COMPONENT}[action]
            return 'No activity found' if component in self.disabled else component
        if args[:3] in [('shell','pm','disable'),('shell','pm','default-state')]:
            op=args[2];component=shlex.split(args[-1])[0]
            self.operations.append((op,component))
            if op=='disable':
                if self.defect!='ignored-disable':self.disabled.add(component)
                state='disabled'
            else:
                self.disabled.discard(component);state='default'
            return f'Component {{com.android.settings/{component.split("/")[1].replace(".","com.android.settings.",1)}}} new state: {state}\n'
        if args[:3]==('shell','cmd','notification'):return ''
        if args==('shell','dumpsys','package',APP):return 'android.permission.POST_NOTIFICATIONS: granted=true, flags=[ USER_SET ]'
        raise RuntimeError(f'Unexpected command {args[2:4]}')
    def preferences(self):return self.prefs.copy()
    def granted(self):return True
    def zen(self):return '0'
    def focused_component(self):
        if self.page=='rules':return APP+'/Screen'
        c=APP_COMPONENT if self.page=='fallback' else CHANNEL_COMPONENT
        return c.replace('/.', '/com.android.settings.')
    def candidates(self,text,*,package=APP,clickable=False):
        if self.page=='rules' and package==APP:
            if text in ('Individual sounds','Configure in Android',self.status):return [{'text':text,'enabled':'true'}]
        if self.page=='fallback' and package=='com.android.settings':
            if text=='pulse' and self.defect!='wrong-app':return [{'text':text}]
            if text=='Individual sound '+A[-12:] and self.defect!='wrong-personal':return [{'text':text}]
        if self.page=='channel' and text=='Individual sound '+A[-12:]:return [{'text':text}]
        return []
    def nodes(self):return []
    def contains(self,text,**kw):
        if self.page!='rules' or text not in (self.status,'Category available · '+A[-12:]):raise RuntimeError('Missing actual status')
    def tap(self,node):
        if node['text']!='Configure in Android':raise RuntimeError('Unexpected action')
        if CHANNEL_COMPONENT not in self.disabled:
            self.page='channel';self.status='Requested Android settings. Sound selection has not been verified.'
        elif APP_COMPONENT not in self.disabled:
            self.page='fallback';self.status='Find the category by its code in Android app notification settings.'
        else:
            self.status='Requested Android settings. Sound selection has not been verified.' if self.defect=='false-success' else 'Could not configure category.'
            if self.defect=='changed-prefs':self.prefs.pop(B)
    def back(self):self.page='rules'
    def control(self,path):
        from personal_sound_routing import LOCAL_EFFECT_COUNTERS
        return {k:int(k=='posts' and self.defect=='side-effect' and self.status=='Could not configure category.') for k in LOCAL_EFFECT_COUNTERS}
    def deliver(self,uid,case,rules):
        self.deliveries.append((uid,case,dict(rules)))
        if self.defect=='bad-delivery' and self.disabled=={CHANNEL_COMPONENT,APP_COMPONENT}:raise RuntimeError('Expected actual selected/peer route failed')

class SettingsFailureTest(unittest.TestCase):
    def test_exact_resolver_disable_and_restore(self):
        ux=SettingsModel();base=settings_baseline(ux.adb)
        disable_target(ux.adb,base,CHANNEL_COMPONENT)
        self.assertEqual(ux.disabled,{CHANNEL_COMPONENT})
        disable_target(ux.adb,base,APP_COMPONENT)
        self.assertEqual(ux.disabled,{CHANNEL_COMPONENT,APP_COMPONENT})
        self.assertFalse(restore_settings(ux.adb,base))  # Interrupted child state repaired, not a clean result.
        self.assertEqual(ux.disabled,set());self.assertEqual(settings_baseline(ux.adb),base)
        self.assertTrue(restore_settings(ux.adb,base))
    def test_reject_ambiguous_or_nondefault_state_without_mutation(self):
        for ux in (SettingsModel('ambiguous'),SettingsModel()):
            if ux.defect is None:ux.enabled.add(CHANNEL_COMPONENT)
            with self.assertRaises(RuntimeError):settings_baseline(ux.adb)
            self.assertEqual(ux.operations,[])
    def scenario(self,ux):
        with redirect_stdout(StringIO()),patch('personal_sound_settings_failure.start_personal_case',return_value=({101:PEER,102:OWNER},ux.deliver,{})),patch('personal_sound_settings_failure.single_tone_rule',return_value=(A,BASE.copy())):
            settings_failure_case(ux,poll)
    def test_real_case_requests_fallback_failure_restored_and_routes(self):
        ux=SettingsModel();self.scenario(ux)
        self.assertEqual(ux.disabled,set())
        self.assertEqual(ux.operations,[('disable',CHANNEL_COMPONENT),('disable',APP_COMPONENT),('default-state',CHANNEL_COMPONENT),('default-state',APP_COMPONENT)])
        self.assertEqual([(uid,case) for uid,case,_ in ux.deliveries],[(102,'first-low'),(101,'first-low')]*4)
    def test_no_false_success_ignore_disable_or_peer_effect_and_cleanup(self):
        for defect in ('false-success','ignored-disable','changed-prefs','side-effect','bad-delivery','wrong-app','wrong-personal'):
            with self.subTest(defect=defect):
                ux=SettingsModel(defect)
                with self.assertRaises(RuntimeError):self.scenario(ux)
                self.assertEqual(ux.disabled,set())
    def test_dispatch(self):
        from sequential_qa import acceptance_registry
        name='ux-personal-sounds-settings-failure'
        self.assertIn(name,acceptance_registry())
        with patch('personal_sound_settings_failure.settings_failure_case') as handler:
            personal_case_checks(object(),poll,object())[name]()
            self.assertEqual(handler.call_count,1)
