"""Model regressions for exact lifetime category cleanup, not device PASS."""
import unittest
from unittest.mock import Mock, patch
from contextlib import redirect_stdout
import io
from personal_sound_lifetime import removed_categories, lifetime_case, lifetime_files_clean, scoped_active_keys
from test_personal_sound_evidence import OWNER, A, B, DEFAULT, pref, KEY, TEST_KEY

PEER='d'*64
C='ntf-message-personal-'+PEER+'-'+'e'*64
NORMAL='ntf-message-2'

class LifetimeTest(unittest.TestCase):
    def test_only_old_active_and_disabled_categories_may_be_removed(self):
        before={A:pref(A,DEFAULT),B:pref(B,DEFAULT),C:pref(C,DEFAULT),NORMAL:pref(NORMAL,'null',importance=2)}
        good={C:before[C],NORMAL:before[NORMAL]}
        self.assertTrue(removed_categories(before,good,OWNER,{A,B}))
        self.assertTrue(removed_categories(before,{**good,A:pref(A,DEFAULT,deleted='true')},OWNER,{A,B}))
        for bad in (before,{**good,A:before[A]}, {**good,B:before[B]}, {NORMAL:before[NORMAL]},
                    {**good,C:pref(C,'null')}, {**good,A:pref(B,DEFAULT,deleted='true')},
                    {**good,'other':pref('other','null')}):
            self.assertFalse(removed_categories(before,bad,OWNER,{A,B}))
        self.assertFalse(removed_categories(before,good,OWNER,{A}))
        self.assertFalse(removed_categories(before,good,PEER,{A,B}))

    def test_old_scope_all_message_and_test_keys(self):
        other=KEY.replace(OWNER,PEER)
        self.assertEqual(scoped_active_keys([KEY,TEST_KEY,other],OWNER),{KEY,TEST_KEY})
        self.assertEqual(scoped_active_keys([other],OWNER),set())
        for bad in ([KEY,KEY],[KEY.replace('|5133382|','|0|')],[KEY+'broken']):
            with self.assertRaises(RuntimeError): scoped_active_keys(bad,OWNER)

    def test_sound_store_separation_requires_both_active_records_and_no_plaintext_canary(self):
        safe={101:b'\x11'*80,102:b'\x22'*80}
        self.assertTrue(lifetime_files_clean(safe,['https://127.0.0.1:18765','qa-channel']))
        for bad in ({101:safe[101]},{**safe,102:safe[101]}, {**safe,101:b'qa-channel'+b'x'*40},{**safe,101:b''}):
            self.assertFalse(lifetime_files_clean(bad,['https://127.0.0.1:18765','qa-channel']))

    def test_lifetime_uses_real_rule_setup_and_preserves_disabled_preference_before_logout(self):
        for fault in ('none','disabled-route','peer-prefs'):
            ux=Mock(); logout=Mock()
            old={A:pref(A,DEFAULT),B:pref(B,DEFAULT),C:pref(C,DEFAULT)}
            order=[]
            def deliver(uid,case,rules):
                order.append((uid,case,dict(rules)))
                if fault=='disabled-route' and len(order)==2:raise RuntimeError('disabled rule routed')
                return 'qa-channel',f'QA{len(order):010d}'
            def guard(*args):
                if fault=='peer-prefs' and len(order)>2:raise RuntimeError('peer preference changed')
            with redirect_stdout(io.StringIO()),patch('personal_sound_lifetime.start_personal_case',return_value=({101:OWNER,102:PEER},deliver,{})), \
                 patch('personal_sound_lifetime.single_tone_rule',return_value=(C,{C:old[C]})),patch('personal_sound_lifetime.open_rules'), \
                 patch('personal_sound_lifetime.exit_home'),patch('personal_sound_lifetime.add_rule',side_effect=[(B,{B:old[B],C:old[C]}),(A,old)]), \
                 patch('personal_sound_lifetime.return_rule'),patch('personal_sound_lifetime._scroll_action'),patch('personal_sound_lifetime.guard_state',side_effect=guard), \
                 patch('personal_sound_lifetime.select_tone',return_value=(old,'tone')):
                if fault=='none':
                    lifetime_case(ux,None,logout)
                    data=logout.call_args.kwargs['personal']
                    self.assertEqual(data['owners'],{101:OWNER,102:PEER})
                    self.assertEqual((data['active'],data['disabled'],data['peer']),(A,B,C))
                    self.assertEqual(data['disabled_events'],{'QA0000000001','QA0000000002'})
                    self.assertEqual(order[0][2],{(PEER,42):C,(OWNER,43):B})
                    self.assertEqual(order[1][2],{(PEER,42):C})
                    self.assertEqual(order[-1][2],{(PEER,42):C,(OWNER,42):A})
                else:
                    with self.assertRaises(RuntimeError):lifetime_case(ux,None,logout)
                    logout.assert_not_called()
if __name__=='__main__':unittest.main()
