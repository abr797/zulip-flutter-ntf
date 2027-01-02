"""Host tests for the disposable access fixture and fail-closed event receipts."""
import copy
import unittest
from unittest.mock import patch

from personal_sound_fixture import personal_candidate
from personal_sound_access import access_receipt, access_ack, paused_late
from personal_sound_access_fixture import change_access, access_denied
from test_personal_sound_fixture import account

def private_account(uid=102):
    a=account(uid)
    a['register']['last_event_id']=-1
    for field in ('streams','subscriptions'):
        row=next(r for r in a['register'][field] if r['stream_id']==45)
        row.update(invite_only=True,is_web_public=False,history_public_to_subscribers=False,
                   can_add_subscribers_group={'direct_members':[],'direct_subgroups':[]},
                   can_subscribe_group={'direct_members':[],'direct_subgroups':[]})
    return a

class AccessTest(unittest.TestCase):
    def test_exact_mutations_and_restricted_wire(self):
        a=private_account()
        old=copy.deepcopy(a)
        a,event,saved=change_access(a,102,'rename',None)
        self.assertEqual(event,dict(id=0,type='stream',op='update',stream_id=45,
                                    name='qa-zz-45',property='name',value='qa-renamed-45'))
        self.assertEqual(old,private_account())
        self.assertEqual(personal_candidate(a,102,'access-renamed')[0]['display_recipient'],'qa-renamed-45')
        self.assertFalse(access_denied(a,45))
        a,event,saved=change_access(a,102,'revoke',saved)
        self.assertEqual(event,dict(id=1,type='subscription',op='remove',
                                    subscriptions=[dict(stream_id=45,name='qa-renamed-45')]))
        self.assertTrue(access_denied(a,45))
        self.assertIsNone(personal_candidate(a,102,'cap-45'))
        self.assertIsNotNone(personal_candidate(a,102,'cap-46'))
        a,event,saved=change_access(a,102,'restore',saved)
        self.assertEqual(event['id'],2)
        self.assertEqual(event['op'],'add')
        self.assertEqual(event['subscriptions'],[next(r for r in a['register']['subscriptions'] if r['stream_id']==45)])
        self.assertFalse(access_denied(a,45))
        self.assertIsNotNone(personal_candidate(a,102,'cap-45'))
        for eid,mode,channel in ((3,'delete',45),(4,'delete-picker',46)):
            a,event,saved=change_access(a,102,mode,saved)
            self.assertEqual(event,dict(id=eid,type='stream',op='delete',stream_ids=[channel]))
            self.assertTrue(access_denied(a,channel))
            self.assertIsNone(personal_candidate(a,102,f'cap-{channel}'))
        self.assertFalse(access_denied(a,44))
        self.assertFalse(access_denied(private_account(101),45))

    def test_wrong_account_mode_permissions_or_duplicate_fails_without_mutation(self):
        for defect in ('peer','mode','public','group','duplicate','wrong-name','not-opted-in','restore-first'):
            a=private_account()
            uid,mode=102,'rename'
            if defect=='peer': a=private_account(101); uid=101
            elif defect=='mode': mode='unknown'
            elif defect=='public': a['register']['streams'][3]['invite_only']=False
            elif defect=='group': a['register']['subscriptions'][3]['can_subscribe_group']['direct_members']=[102]
            elif defect=='duplicate': a['register']['streams'].append(a['register']['streams'][3])
            elif defect=='wrong-name': a['register']['streams'][3]['name']='other'
            elif defect=='not-opted-in': a['personal_sounds']=False
            elif defect=='restore-first': mode='restore'
            before=copy.deepcopy(a)
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                change_access(a,uid,mode,None)
            self.assertEqual(a,before)

    def test_receipt_requires_exact_target_counter_and_ack_not_peer(self):
        before=dict(catalog_event_count={'101':0,'102':0},catalog_last={'101':-1,'102':-1},
                    catalog_ack={'101':-1,'102':-1},logins={'101':1,'102':1},
                    posts={'101':0,'102':1},post_attempts={'101':0,'102':1},publishes={'101':2,'102':3},
                    registers={'101':1,'102':1})
        receipt=dict(user=102,mode='rename',stream_id=45,event_id=0)
        after=copy.deepcopy(before)
        after.update(catalog_event_count={'101':0,'102':1},catalog_last={'101':-1,'102':0})
        self.assertTrue(access_receipt(before,after,receipt,'rename',45))
        self.assertFalse(access_ack(before,after,receipt,'rename',45))
        ack=copy.deepcopy(after); ack['catalog_ack']['102']=0
        self.assertTrue(access_ack(before,ack,receipt,'rename',45))
        for field,value in (('user',101),('mode','delete'),('stream_id',46),('event_id',1),('event_id',False)):
            self.assertFalse(access_receipt(before,ack,{**receipt,field:value},'rename',45))
        for field,value in (('catalog_event_count',{'101':1,'102':1}),('catalog_last',{'101':0,'102':0}),
                            ('catalog_ack',{'101':0,'102':0}),('catalog_ack',{'101':-1,'102':1}),
                            ('publishes',{'101':3,'102':3}),('logins',{'101':1,'102':2}),('registers',{'101':1,'102':2})):
            self.assertFalse(access_ack(before,{**ack,field:value},receipt,'rename',45))

    def test_registered_device_case_dispatches_the_access_handler(self):
        from personal_sound_routing import ACCESS_SUITE, personal_case_checks
        from sequential_qa import acceptance_registry, fixture_name_for
        self.assertIn(ACCESS_SUITE,acceptance_registry())
        self.assertEqual(fixture_name_for(ACCESS_SUITE),'managed-personal-fixture.json')
        ux,wait,observe=object(),object(),object()
        with patch('personal_sound_access.access_case') as handler:
            personal_case_checks(ux,wait,observe)[ACCESS_SUITE]()
            handler.assert_called_once_with(ux,wait,observe)

    def test_late_publication_precedes_mutation_and_resume_even_on_failure(self):
        # Caller contract only, not Android or bridge runtime results.
        for fail in (None,'body','pause'):
            calls=[]
            cursor,late,owner='QA0000000001','QA0000000002','a'*64
            class Model:
                paused=False
                def control(self,path,value=None):
                    if path=='/stream-control':
                        self.paused=value['pause']
                        calls.append('pause' if self.paused else 'resume')
                        if self.paused and fail=='pause':raise OSError('injected pause response loss')
                        return {'ok':True}
                    if path!='/stats':raise AssertionError(path)
                    return dict(active={'101':1,'102':0 if self.paused else 1},
                                subscriptions={'101':1,'102':1 if not calls or self.paused else 2},
                                last_since_event={'101':None,'102':cursor},
                                logins={},posts={},post_attempts={})
                def wait_state(self,predicate,*_):
                    if not predicate(self.control('/stats')):raise AssertionError('Receipt mismatch')
                    calls.append('paused-ack' if self.paused else 'cursor-ack')
            ux=Model()
            def publish(*args):
                self.assertTrue(ux.paused)
                calls.append('publish')
                return 'qa-zz-46',late
            with patch('personal_sound_access.publish_personal',side_effect=publish), \
                 patch('personal_sound_access.absent',side_effect=lambda *_:calls.append('absent')), \
                 patch('personal_sound_access.observe_route') as observed, \
                 patch('personal_sound_access.guard_state'):
                def execute():
                    with paused_late(ux,None,owner,{},set(),'cap-46',cursor):
                        calls.append('mutate')
                        if fail=='body':raise RuntimeError('injected')
                if fail=='pause':
                    with self.assertRaises(OSError):execute()
                    self.assertEqual(calls,['pause','resume'])
                    observed.assert_not_called()
                elif fail=='body':
                    with self.assertRaises(RuntimeError):execute()
                    self.assertEqual(calls,['pause','paused-ack','publish','absent','mutate','resume'])
                    observed.assert_not_called()
                else:
                    execute()
                    self.assertEqual(calls,['pause','paused-ack','publish','absent','mutate','absent','resume','cursor-ack'])
                    observed.assert_called_once_with(ux,None,late,owner,'ntf-message-2',2)
                self.assertFalse(ux.paused)
