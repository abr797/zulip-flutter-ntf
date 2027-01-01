"""Host-mode regressions for negative delivery evidence, never actual device PASS."""
import unittest
from unittest.mock import patch, Mock
from contextlib import redirect_stdout
import io
from personal_sound_blocks import block_transition, received_without_display, permission_state, category_block_case, permission_block_case, blocked_local_test, PERMISSION
from personal_sound_routing import publish_personal, LOCAL_EFFECT_COUNTERS
from test_personal_sound_evidence import OWNER, APP, A, B, KEY, DEFAULT, TEST_KEY, pref

EVENT='QA0000000001'

class BlockEvidenceTest(unittest.TestCase):
    def test_exact_target_block_preserves_every_other_preference(self):
        before={A:pref(A,DEFAULT),B:pref(B,DEFAULT)}
        after={**before,A:pref(A,DEFAULT,importance=0,lock='4')}
        self.assertTrue(block_transition(before,after,A))
        for bad in (before,{A:after[A]}, {**after,B:pref(B,DEFAULT,importance=0)},
                    {**after,A:pref(A,'null',importance=0,lock='4')},
                    {**after,A:pref(A,DEFAULT,importance=0,lock='0')},
                    {**after,A:pref(A,DEFAULT,importance=0,lock='4',deleted='true')}):
            self.assertFalse(block_transition(before,bad,A))

    def test_permission_requires_unique_explicit_row_and_flags(self):
        row='      android.permission.POST_NOTIFICATIONS: granted=false, flags=[ USER_SET|USER_FIXED ]'
        self.assertEqual(permission_state(row),(False,{'USER_SET','USER_FIXED'}))
        for bad in ('',row+'\n'+row,row.replace('false','unknown')):
            with self.assertRaises(RuntimeError): permission_state(bad)

    def test_exact_cursor_and_absent_active_key_required(self):
        class Model:
            def __init__(self,mode):
                self.mode=mode; self.paused=False; self.controls=[]; self.subs=2
            def adb(self,*args):
                return KEY if self.mode=='display' else ''
            def control(self,path,value=None):
                if path=='/stats':
                    return {'subscriptions':{'102':self.subs},'active':{'102':0 if self.paused else 1},
                            'last_since_event':{'102':EVENT if self.mode!='wrong-cursor' else 'QA0000000002'}}
                self.controls.append(value['pause']);self.paused=value['pause']
                if not self.paused: self.subs+=1
                return {'ok':True}
            def wait_state(self,predicate,label,timeout=90):
                if not predicate(self.control('/stats')): raise RuntimeError(label)
        for mode in ('good','display','wrong-cursor'):
            with self.subTest(mode=mode),patch('personal_sound_blocks.time.sleep'):
                ux=Model(mode)
                if mode=='good':
                    received_without_display(ux,102,EVENT,OWNER,lambda:None)
                    self.assertEqual(ux.controls,[True,False])
                else:
                    with self.assertRaises(RuntimeError):
                        received_without_display(ux,102,EVENT,OWNER,lambda:None)
                    self.assertFalse(ux.paused)

    def test_actual_bridge_publish_requires_exact_fresh_anchor_and_counter(self):
        for defect in ('none','wrong-anchor','bad-id','old-id','peer','no-publish'):
            with self.subTest(defect=defect):
                ux=Mock()
                ux.adb.return_value=KEY if defect=='old-id' else ''
                count={'101':1,'102':2}
                new={'101':2 if defect=='peer' else 1,'102':2 if defect=='no-publish' else 3}
                result={'sent':1,'failed':0,'message_id':10220 if defect=='wrong-anchor' else 10221,
                        'event_id':'other' if defect=='bad-id' else EVENT}
                ux.control.side_effect=[{'publishes':count},result,{'publishes':new}]
                if defect=='none':
                    self.assertEqual(publish_personal(ux,102,'first-low',set()),('qa-channel',EVENT))
                else:
                    with self.assertRaises(RuntimeError): publish_personal(ux,102,'first-low',set())

    def test_category_case_cannot_send_sentinel_before_block_receipt(self):
        for original in (True,False):
            for receipt in (True,False):
                with self.subTest(original=original,receipt=receipt),redirect_stdout(io.StringIO()):
                    ux=Mock()
                    ux.candidates.return_value=[True]
                    ux.focused_component.return_value=APP+'/Screen'
                    deliver=Mock()
                    owners={101:'c'*64,102:OWNER}
                    with patch('personal_sound_blocks.start_personal_case',return_value=(owners,deliver,{})), \
                         patch('personal_sound_blocks.open_rules'),patch('personal_sound_blocks.add_rule',return_value=(A,{})), \
                         patch('personal_sound_blocks.return_rule'),patch('personal_sound_blocks.guard_state'), \
                         patch('personal_sound_blocks._scroll_action'),patch('personal_sound_blocks.block_category_ui',return_value={}), \
                         patch('personal_sound_blocks.blocked_local_test') as local, \
                         patch('personal_sound_blocks.publish_personal',return_value=('qa-channel',EVENT)), \
                         patch('personal_sound_blocks.received_without_display',side_effect=None if receipt else RuntimeError('missing receipt')), \
                         patch('personal_sound_blocks.absent'),patch('personal_sound_blocks._focus',return_value=True):
                        def poll(read,label): return read()
                        if receipt:
                            category_block_case(ux,poll,original=original)
                            self.assertEqual([x.args[:2] for x in deliver.call_args_list],
                                [(102,'first-high' if original else 'first-low'),
                                 (102,'first-low' if original else 'fallback-low'),(101,'first-low')])
                        else:
                            with self.assertRaises(RuntimeError): category_block_case(ux,poll,original=original)
                            self.assertEqual(deliver.call_count,1)
                        self.assertEqual(local.call_count,0 if original else 1)

    def test_local_test_requires_absence_and_no_server_effects(self):
        for fault in ('none','fresh-key','peer-key','publish'):
            with self.subTest(fault=fault),patch('personal_sound_blocks._focus',return_value=True), \
                 patch('personal_sound_blocks._scroll_action',return_value='Test'),patch('personal_sound_blocks.time.sleep'):
                ux=Mock(); guard=Mock()
                ux.adb.side_effect=['']+[TEST_KEY if fault=='fresh-key' else TEST_KEY.replace(OWNER,'b'*64) if fault=='peer-key' else '']*3
                stats=dict.fromkeys(LOCAL_EFFECT_COUNTERS,0)
                ux.control.side_effect=[stats,{**stats,'publishes':int(fault=='publish')}]
                if fault=='none':
                    blocked_local_test(ux,None,OWNER,'blocked',guard)
                    ux.contains.assert_called_once_with('blocked')
                    ux.tap.assert_called_once_with('Test')
                    self.assertEqual(guard.call_count,4)
                else:
                    with self.assertRaises(RuntimeError): blocked_local_test(ux,None,OWNER,'blocked',guard)

    def test_permission_case_receipt_failure_always_restores_flags_and_grant(self):
        for fault in ('none','first','peer','local','unsettled'):
            with self.subTest(fault=fault),redirect_stdout(io.StringIO()):
                ux=Mock(); granted=True; flags={'USER_SET'}; commands=[]
                initial={'subscriptions':{'101':1,'102':1},'active':{'101':1,'102':1},'logins':{},'post_attempts':{}}
                fresh={**initial,'subscriptions':{'101':2,'102':2}}
                ux.control.return_value=initial
                def adb(*args):
                    nonlocal granted
                    if args[:2]==('shell','dumpsys'):
                        return 'android.permission.POST_NOTIFICATIONS: granted='+str(granted).lower()+', flags=[ '+'|'.join(sorted(flags))+' ]'
                    commands.append(args)
                    self.assertEqual(args[:2],('shell','pm'))
                    self.assertEqual(args[3:5],(APP,PERMISSION))
                    if args[2]=='revoke': granted=False
                    elif args[2]=='grant': granted=True
                    elif args[2]=='set-permission-flags' and fault!='unsettled': flags.update({'USER_SET','USER_FIXED'})
                    elif args[2]=='clear-permission-flags':
                        self.assertEqual(args[5:],('user-fixed',))
                        flags.discard('USER_FIXED')
                    return ''
                ux.adb.side_effect=adb
                ux.preferences.return_value={}
                ux.zen.return_value='0'
                def wait_state(predicate,label,seconds):
                    if not predicate(fresh): raise RuntimeError(label)
                ux.wait_state.side_effect=wait_state
                order=[]
                def deliver(uid,case,rules):
                    self.assertTrue(granted)
                    order.append(('deliver',uid))
                def receipt(ux,uid,event,owner,guard):
                    self.assertFalse(granted)
                    guard(); order.append(('receipt',uid))
                    if fault==('first' if uid==102 else 'peer'): raise RuntimeError('missing receipt')
                def local(*args):
                    self.assertFalse(granted)
                    args[-1](); order.append(('local',102))
                    if fault=='local': raise RuntimeError('local test displayed')
                with patch('personal_sound_blocks.start_personal_case',return_value=({101:'c'*64,102:OWNER},deliver,{})), \
                     patch('personal_sound_blocks.open_rules'),patch('personal_sound_blocks.add_rule',return_value=(A,{})), \
                     patch('personal_sound_blocks.return_rule'),patch('personal_sound_blocks.blocked_local_test',side_effect=local), \
                     patch('personal_sound_blocks.publish_personal',side_effect=[('qa-channel',EVENT),('qa-channel','QA0000000002')]), \
                     patch('personal_sound_blocks.received_without_display',side_effect=receipt),patch('personal_sound_blocks.absent'):
                    if fault=='none':
                        permission_block_case(ux,None)
                        self.assertEqual(order,[('deliver',102),('local',102),('receipt',102),('receipt',101),('deliver',102),('deliver',101)])
                    else:
                        with self.assertRaises(RuntimeError): permission_block_case(ux,None)
                        self.assertEqual([x for x in order if x[0]=='deliver'],[('deliver',102)])
                self.assertTrue(granted)
                self.assertEqual(flags,{'USER_SET'})
                self.assertEqual([c[2] for c in commands],['revoke','set-permission-flags','clear-permission-flags','grant'])

if __name__=='__main__': unittest.main()
