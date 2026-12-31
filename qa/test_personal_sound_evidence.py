import unittest
from personal_sound_evidence import active_interception, concrete_tone, distinct_personal_tones, sound_only_transition

APP = 'io.github.abr797.pulse'
OWNER = 'a' * 64
A = 'ntf-message-personal-' + OWNER + '-' + 'b' * 64
B = 'ntf-message-personal-' + OWNER + '-' + 'c' * 64
KEY = '0|' + APP + '|5133382|ntf-message:' + OWNER + ':QA0000000001|10100'
TEST_KEY = '0|' + APP + '|5133382|ntf-message:' + OWNER + ':test:12345678-1234-1234-1234-123456789abc|10100'
TONE = 'content://media/internal/audio/media/17'
OTHER = 'content://media/internal/audio/media/19'
DEFAULT = 'content://settings/system/notification_sound'


def record(key=KEY, channel=A, intercepted='false', intent='PendingIntent{fixture}'):
    return (f'    NotificationRecord(0x1: pkg={APP} user=UserHandle{{0}} importance=3 key={key}: Notification())\n'
            f'      key={key}\n      notification=\n            fullscreenIntent=null\n            contentIntent={intent}\n'
            '            deleteIntent=null\n      publicNotification=\n            None\n'
            f"      effectiveNotificationChannel=NotificationChannel{{mId='{channel}', mImportance=3}}\n"
            f'      mIntercept={intercepted}\n')


def dump(*rows):
    return '  Notification List:\n' + ''.join(rows) + '  Archive:\n' + record()


def pref(category, tone, lock='0', importance=3, bypass='false', deleted='false'):
    return (tone, importance, bypass, f"NotificationChannel{{mId='{category}', mImportance={importance}, mSound={tone}, mBypassDnd={bypass}, mUserLockedFields={lock}, mDeleted={deleted}}}")


class EvidenceTest(unittest.TestCase):
    def test_active_record_requires_exact_identity_and_positive_intercept_field(self):
        self.assertIs(active_interception(dump(record()), KEY, A, 3), False)
        self.assertIs(active_interception(dump(record(intercepted='true')), KEY, A, 3), True)
        for bad in (dump(), dump(record(channel=B)), dump(record(),record()),
                    dump(record().replace('mIntercept=false', 'mIntercept=false\n      mIntercept=true')),
                    dump(record().replace(f'      key={KEY}',f'      key={KEY}\n      key=wrong')),
                    dump(record().replace('importance=3 key=', 'importance=4 key=')),
                    dump(record().replace('mImportance=3', 'mImportance=4')),
                    dump(record().replace('mImportance=3', 'mImportance=3, mImportance=4')),
                    dump(record().replace('mImportance=3', 'mImportance=3, mId=other')),
                    dump(record()).replace('  Archive:', '  Notification List:'),
                    dump(record()).replace('  Archive:\n'+record(),''),
                    dump(record().replace(f'pkg={APP}', 'pkg=other.app'))):
            with self.subTest(case=bad[:25]):
                self.assertIsNone(active_interception(bad, KEY, A, 3))
        self.assertIsNone(active_interception(dump(record()),KEY,A.replace(OWNER,'d'*64),3))

    def test_local_test_requires_exact_reserved_tag_and_null_content_intent(self):
        good=record(TEST_KEY,intent='null')
        self.assertIs(active_interception(dump(good),TEST_KEY,A,3,local_test=True),False)
        for bad in (record(TEST_KEY),
                    good.replace('            contentIntent=null\n',''),
                    good.replace('            contentIntent=null\n','      contentIntent=null\n'),
                    good.replace('            contentIntent=null\n','').replace('            None','            contentIntent=null'),
                    good.replace('            None','            contentIntent=PendingIntent{fixture}'),
                    good.replace('contentIntent=null','contentIntent=null\n            contentIntent=null'),
                    good.replace('contentIntent=null','contentIntent=null\n      contentIntent=PendingIntent{fixture}'),
                    good.replace('      notification=','      notification=\n      notification='),
                    good.replace('      publicNotification=','      fakePublicNotification='),
                    good.replace('contentIntent=null','otherIntent=null'),record(KEY,intent='null')):
            self.assertIsNone(active_interception(dump(bad),TEST_KEY,A,3,local_test=True))
        self.assertIsNone(active_interception(dump(record(KEY,intent='null')),KEY,A,3,local_test=True))
        self.assertIsNone(active_interception(dump(good),TEST_KEY,A,3))
        self.assertIsNone(active_interception(dump(good,good),TEST_KEY,A,3,local_test=True))
        self.assertIsNone(active_interception(dump().replace(record(),good),TEST_KEY,A,3,local_test=True))

    def test_two_concrete_distinct_tones_same_lifetime_only(self):
        self.assertEqual(concrete_tone(TONE+'?title=Tone%20One&canonical=1'), TONE)
        self.assertEqual(concrete_tone(OTHER), OTHER)
        for invalid in ('null', DEFAULT, TONE+'?title=x&canonical=1&canonical=1',TONE+'#x',
                        TONE.replace('/17','/017'),TONE+'?title=%GG&canonical=1',TONE+'?title=x&canonical=0',
                        TONE.replace('internal','external'),TONE.replace('media/17','media/0')):
            self.assertIsNone(concrete_tone(invalid))
        self.assertTrue(distinct_personal_tones(A,pref(A,TONE,'20'),B,pref(B,OTHER,'20')))
        self.assertFalse(distinct_personal_tones(A,pref(A,TONE,'20'),B,pref(B,TONE+'?title=Alias&canonical=1','20')))
        self.assertFalse(distinct_personal_tones(A,pref(A,TONE,'20'),B.replace(OWNER,'d'*64),pref(B.replace(OWNER,'d'*64),OTHER,'20')))
        self.assertFalse(distinct_personal_tones(A,pref(A,TONE,'20'),B,pref(B,OTHER,'20',deleted='true')))
        self.assertFalse(distinct_personal_tones(A,pref(A,TONE,'20'),B,pref(B,OTHER,'0')))

    def test_sound_only_transition_preserves_peers_and_exact_lock(self):
        before={A:pref(A,DEFAULT),B:pref(B,DEFAULT), 'ntf-service':pref('ntf-service','null',importance=2)}
        after={**before,A:pref(A,TONE,'20')}
        self.assertTrue(sound_only_transition(before,after,A))
        for bad in (before, {**after,B:pref(B,OTHER,'20')}, {**after,A:pref(A,TONE,'21')},
                    {**after,A:pref(A,TONE,'20',importance=4)}, {**after,A:pref(A,TONE,'20',bypass='true')},
                    {**after,A:pref(A,TONE,'20',deleted='true')}, {A:after[A],B:after[B]},
                    {**after,A:pref(A,TONE,'20')[:3]+(pref(B,TONE,'20')[3],)}):
            self.assertFalse(sound_only_transition(before,bad,A))


if __name__ == '__main__': unittest.main()
