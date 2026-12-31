import unittest

from personal_sound_routing import category_added, event_key, expected_route
from test_personal_sound_evidence import APP, OWNER, KEY, pref, DEFAULT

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
