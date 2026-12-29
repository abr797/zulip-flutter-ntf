"""Regression fixtures for the public UI and synthetic wire boundaries."""
import unittest
from xml.etree.ElementTree import Element, SubElement

from ux_device import exact_notice_row, exact_report, channel_importance, wait_until
from ux_fixture import channel_topics, requested_message, forward_destination


class UxDeviceTest(unittest.TestCase):
    def row(self, title, body):
        row = Element('node', {'package':'com.android.systemui',
            'resource-id':'com.android.systemui:id/expandableNotificationRow',
            'bounds':'[0,0][300,100]'})
        for value in (title, body):
            SubElement(row, 'node', {'package':'com.android.systemui',
                'text':value,'bounds':'[1,1][200,40]'})
        return row

    def test_title_and_state_must_belong_to_same_leaf_notification(self):
        title='pulse notification service'
        row=self.row(title,'Connected')
        self.assertIs(exact_notice_row(list(row.iter()),title,'Connected'),row)
        other=self.row('Other','Connected')
        wrong=self.row(title,'Waiting')
        self.assertIsNone(exact_notice_row([*wrong.iter(),*other.iter()],title,'Connected'))
        parent=self.row('', '')
        parent.extend([wrong,other])
        self.assertIsNone(exact_notice_row(list(parent.iter()),title,'Connected'))

    def test_topics_only_subscribed_channel_not_bodies_and_latest_id(self):
        account={'register':{'subscriptions':[{'stream_id':42}]},'messages':[
            {'id':1,'stream_id':42,'subject':'alpha','content':'<p>body only</p>'},
            {'id':4,'stream_id':42,'subject':'alpha','content':'<p>different</p>'},
            {'id':2,'stream_id':42,'subject':'','content':'<p>body</p>'},
            {'id':5,'stream_id':43,'subject':'private','content':'<p>secret</p>'}]}
        self.assertEqual(channel_topics(account,42),[{'name':'alpha','max_id':4},{'name':'','max_id':2}])
        self.assertIsNone(channel_topics(account,43))
        self.assertEqual(requested_message(account,1,raw=True)['content'],'body only')
        self.assertIsNone(requested_message(account,5,raw=True))
        self.assertIsNone(requested_message(account,555,raw=True))

    def test_complete_report_schema_and_canaries(self):
        report='\n'.join(['pulse 30.0.276','Connection: Connected','Subscription configured: Yes',
            'Android notification permission: Yes','Message notification categories (app-wide):',
            'Minimum: Not yet created','Low: Enabled','Default: Enabled','High: Not yet created',
            'Maximum: Not yet created','Power saver: No','Exempt from battery optimizations: No',
            'Background restricted: No','Observations in current worker (UTC):',
            'Last connection: 2026-12-29T12:00:00.000Z','Last accepted event (not display): Unknown',
            'Last error category: Unknown','Local test (current session): Submitted to Android'])
        self.assertTrue(exact_report(report,['unrelated-secret']))
        self.assertFalse(exact_report(report+'\nPrivate value: x',[]))
        self.assertFalse(exact_report(report,['12:00:00']))
        self.assertFalse(exact_report(report.replace('Default: Enabled','Default: token'),[]))

    def test_channel_state_and_leaf_wait(self):
        report="NotificationChannel{mId='ntf-message-3', mName=default, mImportance=0, mSound=x}\nNotificationChannel{mId='ntf-message-2', mImportance=2}"
        self.assertEqual(channel_importance(report,'ntf-message-3'),0)
        self.assertEqual(channel_importance(report,'ntf-message-2'),2)
        self.assertIsNone(channel_importance(report,'ntf-message-1'))
        self.assertIsNone(channel_importance(report+"\nNotificationChannel{mId='ntf-message-3', mImportance=3}",'ntf-message-3'))
        leaf=Element('node')
        self.assertIs(wait_until(lambda:leaf,'leaf',seconds=1),leaf)

    def test_forward_requires_same_realm_source_and_exact_recipient(self):
        content='@_**QA Sender|103** [said](https://127.0.0.1:18768/#narrow/channel/42-qa-channel/topic/qa-topic/near/10201):\n```quote\nQA channel 102\n```'
        self.assertEqual(forward_destination(102,{'type':'direct','to':'[103]','content':content}),'dm')
        self.assertEqual(forward_destination(102,{'type':'channel','to':'42','topic':'qa-forward','content':content}),'topic')
        self.assertIsNone(forward_destination(102,{'type':'direct','to':'[103]','content':content+' extra'}))
        self.assertIsNone(forward_destination(101,{'type':'direct','to':'[103]','content':content}))
        self.assertIsNone(forward_destination(102,{'type':'direct','to':'[88]','content':content}))
        self.assertIsNone(forward_destination(102,{'type':'channel','to':'42','topic':'other','content':content}))


if __name__=='__main__': unittest.main()
