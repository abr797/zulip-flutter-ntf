"""Independent API33 text/geometry contract; never device acceptance."""
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from os_diagnostic import dnd_diagnostic, intercept_observation, sound_viewport

APP='io.github.abr797.pulse'
KEY='0|'+APP+'|41|evt-fresh|10123'
OTHER='0|'+APP+'|42|evt-other|10123'

def record(key, value, package=APP, importance=3, channel='ntf-message-3'):
    return (f'    NotificationRecord(0x01234567: pkg={package} user=UserHandle{{0}} id=41 '
            f'tag={key.split(chr(124))[3]} importance={importance} key={key}: Notification(channel={channel}))\n'
            f'      key={key}\n      mIntercept={value}\n'
            f"      effectiveNotificationChannel=NotificationChannel{{mId='{channel}', mImportance=3}}\n")

def dump(*records, trailing=''):
    return 'Current Notification Manager state:\n  Notification List:\n'+''.join(records)+'  \n'+trailing

class InterceptTest(unittest.TestCase):
    def test_exact_active_true_despite_unrelated_archive_match(self):
        report=dump(record(KEY,'true'),record(OTHER,'false'), trailing='  Archive:\n    archived '+KEY+'\n')
        self.assertEqual(intercept_observation(report,KEY,'evt-fresh'),(True,2,False))

    def test_actual_false_cannot_be_substituted_by_other_record(self):
        report=dump(record(KEY,'false'),record(OTHER,'true'),trailing='  Archive:\n    archived '+KEY+'\n')
        self.assertEqual(intercept_observation(report,KEY,'evt-fresh')[0],False)

    def test_wrong_missing_or_duplicate_active_record_is_unknown(self):
        for report in (dump(record(OTHER,'true'), trailing='  Archive:\n'+record(KEY,'true')),
                       dump(record(KEY,'true'),record(KEY,'true')),
                       dump(record(KEY,'true',package='other.app')),
                       dump(record(KEY,'true',importance=2)),
                       dump(record(KEY,'true',channel='ntf-message-2')),
                       dump(record(KEY,'true').replace('      mIntercept=true\n','')),
                       dump(record(KEY,'true').replace('      mIntercept=true','      mIntercept=true\n      mIntercept=false'))):
            with self.subTest(case=report.splitlines()[2][:40]):
                self.assertIsNone(intercept_observation(report,KEY,'evt-fresh')[0])

    def test_duplicate_active_sections_are_unknown(self):
        report=dump(record(KEY,'true'))+dump(record(KEY,'true'))
        self.assertIsNone(intercept_observation(report,KEY,'evt-fresh')[0])

class SustainedDndTest(unittest.TestCase):
    def test_missing_intermediate_live_key_cannot_prove_sustained_failure(self):
        class Ux:
            mode='0'; event=''; count=0; samples=0
            def preferences(self): return {'ntf-message-3':('sound',3,'false','channel')}
            def granted(self): return True
            def zen(self): return self.mode
            def real_notice(self,*args):
                self.count+=1; self.event=f'evt-{self.count}'; return self.event
            def adb(self,*args):
                if args[-2:]==('set_dnd','none'): self.mode='2'; return ''
                if args[-2:]==('set_dnd','off'): self.mode='0'; return ''
                key=KEY.replace('evt-fresh',self.event)
                if args[-2:]==('notification','list'):
                    if self.mode=='2':
                        self.samples+=1
                        if self.samples==2: return ''
                    return key
                if args[-2:]==('notification','--noredact'):
                    return dump(record(key,'true' if self.mode=='2' else 'false'),record(OTHER,'false'),
                                trailing='  Archive:\n    archived '+key+'\n')
                raise AssertionError('Unexpected command')
        ux=Ux(); now=[0]
        def sleep(_): now[0]+=10
        with patch('os_diagnostic.time.monotonic',side_effect=lambda:now[0]), patch('os_diagnostic.time.sleep',side_effect=sleep):
            with self.assertRaisesRegex(RuntimeError,'not sustained'):
                dnd_diagnostic(ux)
        self.assertEqual(ux.zen(),'0')

class SoundViewportTest(unittest.TestCase):
    def test_only_exact_settings_recycler_can_supply_bounded_gesture(self):
        def node(rid, package='com.android.settings', scrollable='true', cls='androidx.recyclerview.widget.RecyclerView'):
            return ET.Element('node', {'package':package,'resource-id':rid,'scrollable':scrollable,
                'class':cls,'bounds':'[0,100][400,800]'})
        def bounds(n): return [0,100,400,800]
        good=node('com.android.settings:id/recycler_view')
        self.assertEqual(sound_viewport([node('other'),good],bounds),[0,100,400,800])
        self.assertIsNone(sound_viewport([good,good],bounds))
        self.assertIsNone(sound_viewport([node('com.android.settings:id/recycler_view',package=APP)],bounds))
        self.assertIsNone(sound_viewport([node('com.android.settings:id/recycler_view',scrollable='false')],bounds))

if __name__=='__main__': unittest.main()
