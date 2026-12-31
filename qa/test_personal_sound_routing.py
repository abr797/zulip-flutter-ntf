import unittest

from personal_sound_routing import (category_added, event_key, expected_route,
    local_test_key, local_effects_unchanged, LOCAL_EFFECT_COUNTERS, personal_dnd_case)
from test_personal_sound_evidence import APP, OWNER, KEY, TEST_KEY, pref, DEFAULT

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

if __name__=='__main__': unittest.main()
