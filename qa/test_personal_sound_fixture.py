import copy
import unittest
from personal_sound_fixture import CASES, personal_candidate, personal_test_payload

# Hand-built wire shape, not an actual Flutter export or bridge execution.
EXPECTED = {
    'first-low': (21,42,'qa-channel',2,0,None,2),
    'second-low': (22,43,'qa-projects',2,0,None,2),
    'fallback-low': (23,44,'qa-unconfigured',2,0,None,2),
    'first-high': (24,42,'qa-channel',4,8,None,2),
    'second-max': (25,43,'qa-projects',5,0,'qa-max',2),
    'fallback-min': (26,44,'qa-unconfigured',1,0,None,1),
    'fallback-default': (27,44,'qa-unconfigured',3,16,None,2),
    'fallback-high': (28,44,'qa-unconfigured',4,8,None,2),
    'fallback-max': (29,44,'qa-unconfigured',5,0,'qa-max',2),
    'cap-45': (30,45,'qa-zz-45',2,0,None,2),
    'cap-46': (31,46,'qa-zz-46',2,0,None,2),
    'cap-47': (32,47,'qa-zz-47',2,0,None,2),
    'cap-48': (33,48,'qa-zz-48',2,0,None,2),
    'cap-49': (34,49,'qa-zz-49',2,0,None,2),
    'cap-50': (35,50,'qa-zz-50',2,0,None,2),
    'cap-51': (36,51,'qa-zz-51',2,0,None,2),
    'cap-52': (37,52,'qa-zz-52',2,0,None,2),
    'cap-53': (38,53,'qa-zz-53',2,0,None,2),
    'access-renamed': (39,45,'qa-zz-45',2,0,None,2),
}


def account(uid):
    streams=[{'stream_id':i,'name':n} for i,n in ((42,'qa-channel'),(43,'qa-projects'),(44,'qa-unconfigured'),
        *((i,f'qa-zz-{i}') for i in range(45,54)))]
    return {'personal_sounds':True,'realm':'https://127.0.0.1:'+('18765' if uid==101 else '18768'),
            'login':{'user_id':uid}, 'register':{'streams':copy.deepcopy(streams),'subscriptions':copy.deepcopy(streams)},
            'messages':[{'id':uid*100+d,'stream_id':ch,'display_recipient':name,'subject':'qa-sounds','type':'stream','sender_id':103}
                        for d,ch,name,*_ in EXPECTED.values()]}


class PersonalFixtureTest(unittest.TestCase):
    def test_every_case_is_an_exact_registered_channel_and_unique_anchor(self):
        self.assertEqual(CASES,EXPECTED)
        for uid in (101,102):
            a=account(uid)
            ids=[]
            for case,(offset,channel,name,priority,flags,folder,default) in EXPECTED.items():
                result=personal_candidate(a,uid,case)
                self.assertIsNotNone(result)
                msg, options = result
                self.assertEqual((msg['id'],msg['stream_id'],msg['display_recipient'],msg['subject']),
                                 (uid*100+offset,channel,name,'qa-sounds'))
                self.assertEqual(options,{'expected_priority':priority,'user_message_flags':flags,
                                          'folder_name':folder,'default_priority':default})
                ids.append(msg['id'])
            self.assertEqual(len(set(ids)),19)

    def test_fail_closed_on_unadmitted_variant_wrong_account_and_bad_case(self):
        a=account(101)
        self.assertIsNone(personal_candidate(a,102,'first-low'))
        self.assertIsNone(personal_candidate(a,101,'anything'))
        self.assertIsNone(personal_candidate(a,True,'first-low'))
        self.assertIsNone(personal_candidate(a,101,[]))
        for marker in (False,None,1,'true'):
            self.assertIsNone(personal_candidate({**a,'personal_sounds':marker},101,'first-low'))
        self.assertIsNone(personal_candidate({**a,'realm':account(102)['realm']},101,'first-low'))

    def test_opt_in_test_wire_matches_pinned_enrollment_shape(self):
        for uid in (101,102):
            a=account(uid)
            payload=personal_test_payload(a,uid)
            self.assertEqual(payload,dict(title='Zulip push · test',
                message='Тестовое уведомление ntfy4zulip. Если вы его видите, подписка работает.',
                priority=3,tags=('white_check_mark','bell'),source='enrollment',user_id=uid))
            self.assertIsNone(personal_test_payload(a,103))
            self.assertIsNone(personal_test_payload(a,101 if uid==102 else 102))
            self.assertIsNone(personal_test_payload({**a,'personal_sounds':False},uid))
            self.assertIsNone(personal_test_payload({**a,'realm':'https://wrong.invalid'},uid))

    def test_invalid_or_ambiguous_channel_and_message_are_not_publishable(self):
        for defect in ('missing-stream','duplicate-stream','wrong-name','missing-subscription','duplicate-subscription',
                       'wrong-channel','wrong-name-in-message','wrong-sender','wrong-type','wrong-topic','missing-anchor','duplicate-anchor','foreign-anchor'):
            a=account(101)
            if defect=='missing-stream': a['register']['streams'].pop(0)
            elif defect=='duplicate-stream': a['register']['streams'].append(a['register']['streams'][0])
            elif defect=='wrong-name': a['register']['streams'][0]['name']='other'
            elif defect=='missing-subscription': a['register']['subscriptions'].pop(0)
            elif defect=='duplicate-subscription': a['register']['subscriptions'].append(a['register']['subscriptions'][0])
            elif defect=='wrong-channel': a['messages'][0]['stream_id']=43
            elif defect=='wrong-name-in-message': a['messages'][0]['display_recipient']='other'
            elif defect=='wrong-sender': a['messages'][0]['sender_id']=102
            elif defect=='wrong-type': a['messages'][0]['type']='private'
            elif defect=='wrong-topic': a['messages'][0]['subject']='other'
            elif defect=='missing-anchor': a['messages'].pop(0)
            elif defect=='duplicate-anchor': a['messages'].append(a['messages'][0])
            elif defect=='foreign-anchor': a['messages'][0]['id']=10221
            with self.subTest(defect=defect):
                self.assertIsNone(personal_candidate(a,101,'first-low'))


if __name__=='__main__': unittest.main()
