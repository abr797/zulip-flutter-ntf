import unittest
import contextlib
import io

from personal_sound_routing import (category_added, event_key, expected_route,
    local_test_key, local_effects_unchanged, LOCAL_EFFECT_COUNTERS, personal_dnd_case, _scroll_action, select_tone, SETTINGS)
from test_personal_sound_evidence import APP, OWNER, KEY, TEST_KEY, pref, DEFAULT, A, B, TONE, OTHER
from test_predecessor_picker import ObservedShapeUx, SYSTEM_COMPONENT

class RoutingEvidenceTest(unittest.TestCase):
    def test_exact_key_only_and_wrong_owner(self):
        self.assertEqual(event_key([KEY],'QA0000000001'),(KEY,OWNER))
        self.assertIsNone(event_key([KEY],'QA0000000002'))
        self.assertIsNone(event_key([KEY.replace(APP,'other.app')],'QA0000000001'))
        for rows,owner in (([KEY,KEY],None),([KEY],'d'*64),
                           ([KEY.replace('|5133382|','|0|')],None),
                           ([KEY+'|extra'],None)):
            with self.subTest(rows=len(rows),owner=owner is not None):
                with self.assertRaises(RuntimeError):
                    event_key(rows,'QA0000000001',owner)

    def test_local_test_requires_single_fresh_correct_owner(self):
        old = TEST_KEY.replace('12345678','87654321')
        self.assertEqual(local_test_key({old},[old,KEY,TEST_KEY],OWNER),TEST_KEY)
        self.assertIsNone(local_test_key({TEST_KEY},[TEST_KEY,KEY],OWNER))
        for keys in ([TEST_KEY,TEST_KEY], [TEST_KEY,old],
                     [TEST_KEY.replace(OWNER,'d'*64)], [TEST_KEY.replace('|5133382|','|0|')],
                     [TEST_KEY+'|extra'], [TEST_KEY.replace('12345678','invalid')]):
            with self.assertRaises(RuntimeError):
                local_test_key(set(),keys,OWNER)

    def test_local_effects_fail_closed_on_missing_or_changed_counter(self):
        before = {key:0 for key in LOCAL_EFFECT_COUNTERS}
        self.assertTrue(local_effects_unchanged(before,{**before,'subscriptions':99}))
        for key in LOCAL_EFFECT_COUNTERS:
            self.assertFalse(local_effects_unchanged(before,{**before,key:1}))
            self.assertFalse(local_effects_unchanged(before,{k:v for k,v in before.items() if k!=key}))

    def test_dnd_fresh_controls_and_restoration_on_failure(self):
        class FakeUx:
            def __init__(self):
                self.mode='0'
            def zen(self): return self.mode
            def granted(self): return True
            def preferences(self): return {'same':'prefs'}
            def adb(self,*args):
                if args == ('shell','cmd','notification','set_dnd','none'): self.mode='2'
                elif args == ('shell','cmd','notification','set_dnd','off'): self.mode='0'
                else: raise AssertionError('Unexpected command')
        def poll(read,description):
            if not read(): raise RuntimeError(description)
        for failed in (False,True):
            ux=FakeUx(); observed=[]
            def deliver(intercepted):
                observed.append((ux.zen(),intercepted))
                if failed and intercepted: raise RuntimeError('No real intercept proof')
            if failed:
                with self.assertRaises(RuntimeError):
                    personal_dnd_case(ux,poll,deliver,ux.preferences())
                self.assertEqual(observed,[('0',False),('2',True)])
            else:
                personal_dnd_case(ux,poll,deliver,ux.preferences())
                self.assertEqual(observed,[('0',False),('2',True),('0',False)])
            self.assertEqual(ux.zen(),'0')

    def test_exact_new_category_preserves_every_peer(self):
        # Literal SHA256 of 64 a's followed by :42.
        category='ntf-message-personal-'+OWNER+'-ba7b37304e3cb9f89a69f30ebdb57fcaff24f01516546bfb59c6f7bb63c1dbf1'
        before={'ntf-message-2':pref('ntf-message-2','null',importance=2)}
        good={**before,category:pref(category,DEFAULT)}
        self.assertEqual(category_added(before,good,OWNER,42),category)
        for bad in (before, {category:good[category]}, {**good,'other':pref('other',DEFAULT)},
                    {**good,'ntf-message-2':pref('ntf-message-2',DEFAULT)},
                    {**good,category:pref(category,DEFAULT,importance=4)},
                    {**good,category:pref(category,DEFAULT,deleted='true')}):
            self.assertIsNone(category_added(before,bad,OWNER,42))
        self.assertIsNone(category_added(before,good,'b'*64,42))
        self.assertIsNone(category_added(before,good,OWNER,43))

    def test_expected_route_is_account_and_channel_scoped(self):
        rules={(OWNER,42):'first',(OWNER,43):'second'}
        for case,expected in {'first-low':('first',3),'first-high':('first',3),
                'second-low':('second',3),'second-max':('second',3),
                'fallback-min':('ntf-message-1',1),'fallback-low':('ntf-message-2',2),
                'fallback-default':('ntf-message-3',3),'fallback-high':('ntf-message-4',4),
                'fallback-max':('ntf-message-5',4)}.items():
            self.assertEqual(expected_route(case,OWNER,rules),expected)
        self.assertEqual(expected_route('first-low','b'*64,rules),('ntf-message-2',2))
        self.assertEqual(expected_route('second-max','b'*64,rules),('ntf-message-5',4))

class SoundSelectorTest(unittest.TestCase):
    def test_native_sound_label_and_fail_closed(self):
        class FakeUx:
            def __init__(self, *, visible=True, enabled=True, duplicate=False,
                         focus=SETTINGS, title=True, package=SETTINGS):
                self.visible=visible; self.focus=focus; self.title=title
                self.package=package; self.swipes=0
                self.sound={'package':package,'enabled':str(enabled).lower(),
                            'clickable':'false','text':'Sound'}
                self.duplicate=duplicate
            def focused_component(self): return self.focus+'/Screen'
            def candidates(self,text,*,package,clickable=False):
                if package != self.package: return []
                if text == 'Individual sound test': return [{'enabled':'true'}] if self.title else []
                if text != 'Sound' or not self.visible or clickable: return []
                return [self.sound]*(2 if self.duplicate else 1)
            def nodes(self):
                return [{'package':self.package,'scrollable':'true',
                         'resource-id':self.package+':id/recycler_view'}]
            def bounds(self,node): return (0,0,100,100)
            def adb(self,*args):
                if args[:3] != ('shell','input','swipe'): raise AssertionError(args)
                self.swipes+=1; self.visible=True
        def poll(read,description,seconds):
            value=read()
            if not value: raise RuntimeError(description)
            return value
        def select(ux,package=SETTINGS):
            return _scroll_action(ux,'Sound',package,'Individual sound test',poll)
        for visible in (True,False):
            ux=FakeUx(visible=visible)
            self.assertIs(select(ux),ux.sound)
            self.assertEqual(ux.swipes,0 if visible else 1)
        for ux in (FakeUx(enabled=False),FakeUx(duplicate=True),FakeUx(focus=APP),FakeUx(title=False)):
            with self.assertRaises(RuntimeError): select(ux)
            self.assertEqual(ux.swipes,0)
        with self.assertRaises(RuntimeError): select(FakeUx(focus=APP,package=APP),APP)

class PersonalPickerTest(unittest.TestCase):
    class Picker(ObservedShapeUx):
        def __init__(self, *, category=A, excluded=(), mutation=None):
            super().__init__()
            self.category=category
            self.focus=SETTINGS+'/Category'
            self.title='Individual sound '+category[-12:]
            self.sound={'enabled':'true','clickable':'false'}
            self.before={A:pref(A, DEFAULT), B:pref(B, DEFAULT)}
            self.prefs=self.before.copy()
            self.taps=[]
            self.mutation=mutation
            self.expected=set(excluded)
            self.chosen=None
            self.reads=0
        def candidates(self,text,*,package,clickable=False):
            if self.focus.startswith(SETTINGS+'/') and package==SETTINGS:
                return [self.sound] if text=='Sound' else [{'enabled':'true'}] if text==self.title else []
            if text=='OK' and package==SYSTEM_COMPONENT.split('/')[0]:
                return [self.ok]
            return []
        def ui_dump_status(self):
            self.reads+=1
            if self.mutation=='choice-changed' and self.reads==2:
                self.rows[2].set('text','Default tone')
            return super().ui_dump_status()
        def preferences(self):
            return self.prefs.copy()
        def granted(self): return True
        def zen(self): return '0'
        def tap(self,n):
            if n is self.sound:
                self.taps.append('Sound')
                self.focus=SYSTEM_COMPONENT
                if self.mutation=='wrong-picker':
                    self.focus=SYSTEM_COMPONENT.split('/')[0]+'/OtherActivity'
                elif self.mutation=='wrong-list':
                    self.view.set('resource-id','android:id/other')
                return
            if n is self.ok:
                self.taps.append('OK')
                self.focus=SETTINGS+'/Category'
                tone=TONE if self.chosen=='private-tone-0' else OTHER
                self.prefs[self.category]=pref(self.category,tone,lock='20')
                if self.mutation=='peer-changed':
                    peer=B if self.category==A else A
                    self.prefs[peer]=pref(peer,OTHER,lock='20')
                return
            if n not in self.rows:
                raise AssertionError('not an observed radio')
            self.chosen=n.get('text')
            if self.chosen in self.expected:
                raise AssertionError('excluded label chosen')
            self.taps.append('radio')
            if self.mutation=='not-selected': return
            for row in self.rows:
                row.set('checked',str(row is n).lower())
            if self.mutation=='focus-lost':
                self.focus='other.app/Activity'
            if self.mutation=='missing-confirm':
                self.root.remove(self.ok)
            if self.mutation=='pre-confirm-peer-change':
                peer=B if self.category==A else A
                self.prefs[peer]=pref(peer,OTHER,lock='20')
        def bounds(self,node):
            if node is self.sound: return (1,1,10,10)
            return super().bounds(node)

    @staticmethod
    def poll(read,description,seconds=45):
        value=read()
        if not value: raise RuntimeError(description)
        return value

    def choose(self,ux,excluded=()):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            result=select_tone(ux,ux.category,ux.before,set(excluded),self.poll)
        self.assertNotIn('private-tone',out.getvalue())
        return result

    def test_actual_personal_selector_reuses_observed_direct_rows(self):
        ux=self.Picker()
        after,label=self.choose(ux)
        self.assertEqual(label,'private-tone-0')
        self.assertEqual(ux.taps,['Sound','radio','OK'])
        self.assertEqual(after[A],pref(A,TONE,lock='20'))
        ux2=self.Picker(category=B,excluded={label})
        ux2.before=after
        ux2.prefs=after.copy()
        final,second=self.choose(ux2,{label})
        self.assertNotEqual(second,label)
        self.assertEqual(final[A],after[A])
        self.assertEqual(final[B],pref(B,OTHER,lock='20'))

    def test_personal_picker_rejects_bad_state_or_changed_peers(self):
        for mutation,expected_taps in (
            ('wrong-picker',['Sound']),('wrong-list',['Sound']),('choice-changed',['Sound']),
            ('not-selected',['Sound','radio']),('focus-lost',['Sound','radio']),
            ('missing-confirm',['Sound','radio']),('pre-confirm-peer-change',['Sound','radio']),
            ('peer-changed',['Sound','radio','OK'])):
            with self.subTest(mutation=mutation):
                ux=self.Picker(mutation=mutation)
                with self.assertRaises(RuntimeError): self.choose(ux)
                self.assertEqual(ux.taps,expected_taps)


if __name__=='__main__': unittest.main()
