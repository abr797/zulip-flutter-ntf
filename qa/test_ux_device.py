"""Regression fixtures for the public UI and synthetic wire boundaries."""
import unittest
from unittest.mock import patch
from xml.etree.ElementTree import Element, SubElement

from ux_device import APP, DeviceUx, exact_notice_row, exact_report, channel_importance, wait_until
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

    def channel_screen(self):
        # Actual Flutter semantics probe of the pinned Channels screen supplies
        # title/panel identifiers, selected tab and a single unlabeled EditText.
        # API33 UIAutomator may omit the separate accessibility hint.
        root=Element('hierarchy')
        def node(parent, **attrs):
            return SubElement(parent,'node',dict({'package':APP,
                'bounds':'[0,0][300,100]','enabled':'true'},**attrs))
        title=node(root,**{'resource-id':'home-page-title','content-desc':'Channels'})
        tab=node(root,**{'content-desc':'Channels','selected':'true','clickable':'true',
                         'bounds':'[0,1800][300,1920]'})
        panel=node(root,**{'resource-id':'home-page-content',
                           'bounds':'[0,100][1080,1800]'})
        field=node(panel,**{'class':'android.widget.EditText','password':'false',
                           'bounds':'[12,110][1068,170]','text':''})
        return root,title,tab,panel,field

    def device(self, root):
        def label(n):
            return ' '.join(n.get(k,'') for k in ('text','content-desc','hint')).strip()
        taps=[]
        api={'adb':lambda *args:'Physical size: 1080x1920',
             'nodes':lambda:list(root.iter('node')),'label':label,
             'tap':taps.append,'APP':APP}
        return DeviceUx(api,None,None,[],None,None,None),taps

    @staticmethod
    def immediate_poll(read, description, *args, **kwargs):
        result=read()
        if result is None: raise RuntimeError('Not observed: '+description)
        return result

    def test_channel_search_field_when_uiautomator_omits_hint(self):
        root,title,tab,panel,field=self.channel_screen()
        device,taps=self.device(root)
        with patch('ux_device.wait_until',side_effect=self.immediate_poll):
            device.open_channels()
            self.assertIs(device.input_field('Find channels and topics'),field)
        self.assertEqual(taps,[tab])

    def test_channel_search_rejects_wrong_page_ambiguous_disabled_and_password_fields(self):
        for defect in ('title','tab','panel','duplicate','disabled','password','outside'):
            with self.subTest(defect=defect):
                root,title,tab,panel,field=self.channel_screen()
                if defect=='title': title.set('content-desc','Inbox')
                elif defect=='tab': tab.set('selected','false')
                elif defect=='panel': panel.set('resource-id','other')
                elif defect=='duplicate': SubElement(panel,'node',dict(field.attrib))
                elif defect=='disabled': field.set('enabled','false')
                elif defect=='password': field.set('password','true')
                elif defect=='outside': panel.remove(field); root.append(field)
                # Even a matching hint cannot bypass confirmation of the correct
                # screen, editable state and unique in-panel field.
                field.set('hint','Find channels and topics')
                device,taps=self.device(root)
                with patch('ux_device.wait_until',side_effect=self.immediate_poll):
                    with self.assertRaises(RuntimeError):
                        device.input_field('Find channels and topics')
                self.assertEqual(taps,[])

    def test_search_result_is_not_the_editable_query(self):
        for title, subtitle in [('qa-channel', None), ('qa-topic', 'qa-channel')]:
            with self.subTest(title=title):
                root,_,_,panel,field=self.channel_screen()
                field.set('text',title)
                field.set('clickable','true')
                row=SubElement(panel,'node',{'package':APP,'class':'android.view.View',
                    'clickable':'true','enabled':'true','bounds':'[12,200][1068,280]',
                    'content-desc':title if subtitle is None else title+'\n'+subtitle})
                device,taps=self.device(root)
                with patch('ux_device.wait_until',side_effect=self.immediate_poll):
                    # Reproduce #27: both the editable query and the actual
                    # clickable row match the old exact-label selector.
                    with self.assertRaisesRegex(RuntimeError,'Not observed: '+title):
                        device.click(title)
                    device.click_search_result(title,channel=subtitle)
                self.assertEqual(taps,[row])

    def test_search_result_rejects_wrong_channel_ambiguity_and_outside_panel(self):
        for defect in ('wrong-channel','ambiguous','outside','disabled','wrong-query'):
            with self.subTest(defect=defect):
                root,_,_,panel,field=self.channel_screen()
                field.set('text','qa-topic')
                node=SubElement(panel,'node',{'package':APP,'class':'android.view.View',
                    'clickable':'true','enabled':'true','bounds':'[12,200][1068,280]',
                    'content-desc':'qa-topic\nqa-channel'})
                if defect=='wrong-channel': node.set('content-desc','qa-topic\nother')
                if defect=='ambiguous': SubElement(panel,'node',dict(node.attrib))
                if defect=='outside': panel.remove(node); root.append(node)
                if defect=='disabled': node.set('enabled','false')
                if defect=='wrong-query': field.set('text','other')
                device,taps=self.device(root)
                with patch('ux_device.wait_until',side_effect=self.immediate_poll):
                    with self.assertRaises(RuntimeError):
                        device.click_search_result('qa-topic',channel='qa-channel')
                self.assertEqual(taps,[])

    def test_search_confirms_focused_edit_and_exact_input_before_hiding_keyboard(self):
        root,_,_,panel,field=self.channel_screen()
        device,taps=self.device(root)
        events=[]
        def tap(n):
            taps.append(n)
            field.set('focused','true')
        def adb(*args):
            events.append(args)
            if args[:3]==('shell','input','text'):
                self.assertEqual(field.get('focused'),'true')
                field.set('text','qa-topic')
            return ''
        device.tap=tap; device.adb=adb
        with patch('ux_device.wait_until',side_effect=self.immediate_poll):
            device.search('qa-topic')
            field.set('text','')
            device.adb=lambda *args: ''
            with self.assertRaises(RuntimeError):
                device.search('qa-topic')
        self.assertIn(('shell','input','text','qa-topic'),events)
        self.assertEqual(taps,[field,field])
        field.set('focused','false')
        field.set('text','')
        device.tap=lambda n: None
        device.adb=lambda *args: self.fail('input before observed focus')
        with patch('ux_device.wait_until',side_effect=self.immediate_poll):
            with self.assertRaises(RuntimeError):
                device.search('qa-topic')

    def test_paste_full_report_via_toolbar_and_exact_single_line_projection(self):
        report='pulse 30.0.276\nConnection: Connected\nSubscription configured: Yes'
        for supplied in (report.replace('\n',''),report.replace('\n',' '),report.replace('\n','')[:-1]):
            with self.subTest(complete=supplied==report.replace('\n','')):
                root,_,_,panel,field=self.channel_screen()
                paste=SubElement(root,'node',{'package':APP,'clickable':'true',
                    'enabled':'true','bounds':'[20,200][200,260]','content-desc':'Paste'})
                device,taps=self.device(root)
                actions=[]
                def tap(n):
                    taps.append(n)
                    if n is field: field.set('focused','true')
                    if n is paste: field.set('text',supplied)
                def adb(*args):
                    actions.append(args)
                    return ''
                device.tap=tap; device.adb=adb
                with patch('ux_device.wait_until',side_effect=self.immediate_poll):
                    if supplied==report.replace('\n',''):
                        device.paste_report(report, ['secret-canary'])
                    else:
                        with self.assertRaises(RuntimeError):
                            device.paste_report(report, ['secret-canary'])
                self.assertEqual(taps,[field,paste])
                self.assertTrue(any(a[:3]==('shell','input','swipe') for a in actions))
                self.assertNotIn(('shell','input','keyevent','279'),actions)
        root,_,_,_,_=self.channel_screen()
        device,taps=self.device(root)
        with self.assertRaisesRegex(RuntimeError,'Unsafe local report paste expected value'):
            device.paste_report('secret\ncanary',['secretcanary'])
        self.assertEqual(taps,[])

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
