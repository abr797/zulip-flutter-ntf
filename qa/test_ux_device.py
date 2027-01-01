"""Regression fixtures for the public UI and synthetic wire boundaries."""
import unittest
from contextlib import redirect_stdout
import io
from unittest.mock import patch
from xml.etree.ElementTree import Element, SubElement

from ux_device import APP, DeviceUx, exact_notice_row, exact_report, message_channel_states, channel_preferences, sound_transition, wait_until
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
        if result is None or result is False or (isinstance(result,(set,list,tuple,dict)) and not result):
            raise RuntimeError('Not observed: '+description)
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

    def test_native_paste_digest_requires_complete_multiline_and_fresh_value(self):
        from clipboard_probe import matches_report, SENTINEL
        import hashlib
        report='pulse 30.0.276\nConnection: Connected\nSubscription configured: Yes'
        for supplied in (report,report.replace('\n',''),report.replace('\n',' '),report[:-1],SENTINEL):
            digest=hashlib.sha256(supplied.encode()).hexdigest()
            self.assertEqual(matches_report(report,digest),supplied==report)
        self.assertFalse(matches_report(SENTINEL,hashlib.sha256(SENTINEL.encode()).hexdigest()))

    def test_diagnostic_copy_uses_actual_paste_even_if_snackbar_expires(self):
        report='\n'.join(['pulse 30.0.276','Connection: Connected','Subscription configured: Yes',
            'Android notification permission: Yes','Message notification categories (app-wide):',
            'Minimum: Not yet created','Low: Enabled','Default: Enabled','High: Not yet created',
            'Maximum: Not yet created','Power saver: No','Exempt from battery optimizations: No',
            'Background restricted: No','Observations in current worker (UTC):',
            'Last connection: 2026-12-29T12:00:00.000Z','Last accepted event (not display): Unknown',
            'Last error category: Unknown','Local test (current session): Submitted to Android'])
        for defect in ('none','snackbar-visible','refreshed-report','stale-paste','truncated-paste','copy-error','disabled-copy','duplicate-copy','absent-copy'):
            with self.subTest(defect=defect):
                diagnostics=Element('hierarchy')
                report_node=SubElement(diagnostics,'node',{'package':APP,'text':report,
                    'bounds':'[12,100][1068,1400]'})
                refreshed=report.replace('12:00:00.000Z','12:00:01.000Z')
                attrs={'package':APP,'text':'Copy report','clickable':'true','enabled':'true',
                    'bounds':'[12,1450][500,1520]'}
                copy=SubElement(diagnostics,'node',attrs)
                if defect=='disabled-copy': copy.set('enabled','false')
                if defect=='duplicate-copy': SubElement(diagnostics,'node',attrs)
                if defect=='absent-copy': diagnostics.remove(copy)
                device,taps=self.device(diagnostics)
                device.private_nodes=device.nodes
                calls=[]
                def tap(n):
                    taps.append(n)
                    if n is copy and defect in ('snackbar-visible','copy-error'):
                        SubElement(diagnostics,'node',{'package':APP,
                            'text':'Report copied' if defect=='snackbar-visible' else 'Could not copy report',
                            'bounds':'[12,1600][1068,1680]'})
                    if n is copy and defect in ('refreshed-report','stale-paste'):
                        report_node.set('text',refreshed)
                device.tap=tap
                import hashlib
                def probe(adb,mode):
                    calls.append(mode)
                    actual=refreshed if defect=='refreshed-report' else report
                    if defect=='truncated-paste': actual=actual[:-1]
                    return hashlib.sha256(actual.encode()).hexdigest()
                with patch('ux_device.wait_until',side_effect=self.immediate_poll), patch('ux_device.probe_action',side_effect=probe):
                    if defect in ('none','snackbar-visible','refreshed-report'):
                        device.copy_diagnostic_report(['canary-secret'])
                        self.assertEqual(taps,[copy])
                        self.assertEqual(calls,['paste'])
                    else:
                        with self.assertRaises(RuntimeError): device.copy_diagnostic_report(['canary-secret'])
                        if defect in ('disabled-copy','duplicate-copy','absent-copy'): self.assertEqual(taps,[])
                        if defect=='copy-error': self.assertEqual(taps,[copy])
                        if defect in ('disabled-copy','duplicate-copy','absent-copy','copy-error'): self.assertEqual(calls,[])

    def test_channel_marker_can_be_reached_by_bounded_user_scroll(self):
        root=Element('hierarchy')
        viewport=SubElement(root,'node',{'package':APP,'scrollable':'true',
            'bounds':'[0,120][1080,1650]'})
        SubElement(viewport,'node',{'package':APP,'content-desc':'QA empty 102',
            'bounds':'[12,500][1068,580]'})
        device,taps=self.device(root)
        actions=[]
        def adb(*args):
            actions.append(args)
            if args[:3]==('shell','input','swipe'):
                SubElement(viewport,'node',{'package':APP,'content-desc':'QA channel 102',
                    'bounds':'[12,220][1068,300]'})
            return ''
        device.adb=adb
        def poll(read,description,*args,**kwargs):
            for _ in range(5):
                result=read()
                # ElementTree leaves are false despite a valid observation.
                if result is not None and result is not False: return result
            raise RuntimeError('Not observed: '+description)
        with patch('ux_device.wait_until',side_effect=poll):
            marker=device.reveal_channel_message(102)
        self.assertIn('QA channel 102',device.label(marker))
        self.assertEqual(len(actions),1)
        self.assertEqual(actions[0][:3],('shell','input','swipe'))
        self.assertEqual(taps,[])

    def test_channel_scroll_is_bounded_even_when_old_message_missing(self):
        root=Element('hierarchy')
        viewport=SubElement(root,'node',{'package':APP,'scrollable':'true',
            'bounds':'[0,120][1080,1650]'})
        SubElement(viewport,'node',{'package':APP,'content-desc':'QA empty 102',
            'bounds':'[12,500][1068,580]'})
        device,taps=self.device(root)
        actions=[]
        device.adb=lambda *args: actions.append(args) or ''
        def poll(read,description,*args,**kwargs):
            for _ in range(10): self.assertIsNone(read())
            raise RuntimeError('Not observed: '+description)
        with patch('ux_device.wait_until',side_effect=poll):
            with self.assertRaises(RuntimeError): device.reveal_channel_message(102)
        self.assertEqual(len(actions),3)
        self.assertTrue(all(a[:3]==('shell','input','swipe') for a in actions))
        self.assertEqual(taps,[])

    def test_failed_ux_observation_logs_only_allowlisted_state_and_counts(self):
        root=Element('hierarchy')
        SubElement(root,'node',{'package':APP,'text':'Channels',
            'bounds':'[12,200][1068,280]'})
        SubElement(root,'node',{'package':APP,'text':'secret-canary-do-not-log',
            'bounds':'[12,300][1068,380]'})
        device,_=self.device(root)
        output=io.StringIO()
        with redirect_stdout(output), patch('ux_device.wait_until',side_effect=self.immediate_poll):
            with self.assertRaises(RuntimeError): device.node('qa-topic')
            with self.assertRaises(RuntimeError): device.contains('qa-topic')
        self.assertIn('Channels',output.getvalue())
        self.assertIn('app_nodes',output.getvalue())
        self.assertNotIn('secret-canary-do-not-log',output.getvalue())

    def test_channel_scroll_does_not_guess_at_unrelated_or_ambiguous_viewport(self):
        for defect in ('unrelated','ambiguous'):
            with self.subTest(defect=defect):
                root=Element('hierarchy')
                for _ in range(2 if defect=='ambiguous' else 1):
                    viewport=SubElement(root,'node',{'package':APP,'scrollable':'true',
                        'bounds':'[0,120][1080,1650]'})
                    SubElement(viewport,'node',{'package':APP,
                        'content-desc':'QA empty 101' if defect=='unrelated' else 'QA empty 102',
                        'bounds':'[12,500][1068,580]'})
                device,taps=self.device(root)
                device.adb=lambda *args: self.fail('unexpected swipe on unconfirmed viewport')
                with patch('ux_device.wait_until',side_effect=self.immediate_poll):
                    with self.assertRaises(RuntimeError): device.reveal_channel_message(102)
                self.assertEqual(taps,[])

    def test_pin_header_uses_visible_preview_and_count_not_android_tooltip(self):
        root=Element('hierarchy')
        row=SubElement(root,'node',{'package':APP,'clickable':'true','enabled':'true',
            'bounds':'[0,100][1080,210]','content-desc':'QA channel 102\n1'})
        SubElement(root,'node',{'package':APP,'clickable':'true','enabled':'true',
            'bounds':'[20,300][1000,430]','content-desc':'QA Sender\n10:53 PM\nQA channel 102'})
        device,taps=self.device(root)
        with patch('ux_device.wait_until',side_effect=self.immediate_poll):
            with self.assertRaisesRegex(RuntimeError,'Not observed: Pinned messages'):
                device.contains('Pinned messages (1)')
            self.assertIs(device.pin_header('QA channel 102'),row)
            row.set('content-desc','QA channel 102\n2')
            with self.assertRaises(RuntimeError): device.pin_header('QA channel 102')
        self.assertEqual(taps,[])

    def test_pin_header_rejects_disabled_or_duplicate_preview_count(self):
        for defect in ('disabled','duplicate','wrong-preview'):
            with self.subTest(defect=defect):
                root=Element('hierarchy')
                attrs={'package':APP,'clickable':'true','enabled':'true',
                    'bounds':'[0,100][1080,210]','content-desc':'QA channel 102\n1'}
                row=SubElement(root,'node',attrs)
                if defect=='disabled': row.set('enabled','false')
                if defect=='duplicate': SubElement(root,'node',attrs)
                if defect=='wrong-preview': row.set('content-desc','QA channel 101\n1')
                device,taps=self.device(root)
                with patch('ux_device.wait_until',side_effect=self.immediate_poll):
                    with self.assertRaises(RuntimeError): device.pin_header('QA channel 102')
                self.assertEqual(taps,[])

    def test_android_category_switch_requires_focused_settings_exact_category_and_unique_control(self):
        for defect in ('none','unlabeled-header','qualified-master','redirected-category','app-wide','wrong-focus','unknown-focus','conflicting-focus','wrong-channel','ambiguous','disabled','unchecked-master','unrelated-sibling'):
            with self.subTest(defect=defect):
                root=Element('hierarchy')
                attrs={'package':'com.android.settings','bounds':'[0,0][1080,300]',
                       'enabled':'true'}
                if defect not in ('unlabeled-header','qualified-master'):
                    title='ntfy messages (low priority)' if defect=='wrong-channel' else 'ntfy messages (default priority)'
                    for _ in range(2): SubElement(root,'node',dict(attrs,text=title))
                    if defect=='app-wide':
                        SubElement(root,'node',dict(attrs,text='ntfy messages (low priority)'))
                bar=SubElement(root,'node',dict(attrs,clickable='true'))
                label='All ntfy messages (default priority) notifications' if defect=='qualified-master' else 'Allow notifications'
                SubElement(bar,'node',dict(attrs,text=label))
                switch=SubElement(bar,'node',dict(attrs,**{'class':'android.widget.Switch',
                    'checkable':'true','checked':'true','bounds':'[800,120][1050,250]'}))
                if defect=='ambiguous': SubElement(bar,'node',dict(switch.attrib))
                if defect=='disabled': switch.set('enabled','false')
                if defect=='unchecked-master':
                    switch.set('checked','false')
                    SubElement(bar,'node',dict(switch.attrib,checked='true'))
                if defect=='unrelated-sibling':
                    bar.remove(switch)
                    unrelated=SubElement(root,'node',dict(attrs,clickable='true'))
                    unrelated.append(switch)
                device,taps=self.device(root)
                focused={'app-wide':'com.android.settings/.Settings$AppNotificationSettingsActivity',
                         'redirected-category':'com.android.settings/.SubSettings',
                         'wrong-focus':APP+'/.MainActivity'}.get(defect,'com.android.settings/.notification.app.ChannelPanelActivity')
                def adb(*args):
                    if args==('shell','dumpsys','window'):
                        if defect=='unknown-focus': return 'mCurrentFocus=null'
                        report='mCurrentFocus=Window{test u0 '+focused+'}'
                        if defect=='conflicting-focus':
                            report+='\n mCurrentFocus=Window{test u0 '+APP+'/.MainActivity}'
                        return report
                    self.fail('unexpected adb action')
                device.adb=adb
                with patch('ux_device.wait_until',side_effect=self.immediate_poll):
                    if defect in ('none','qualified-master','redirected-category'):
                        self.assertIs(device.default_category_switch(),switch)
                    else:
                        with self.assertRaises(RuntimeError): device.default_category_switch()
                self.assertEqual(taps,[])

    def test_personal_switch_cannot_match_peer_or_ordinary_category(self):
        title='Individual sound abcdef012345'
        for defect in ('none','wrong-personal','app-wide','ordinary-peer'):
            with self.subTest(defect=defect):
                root=Element('hierarchy')
                attrs={'package':'com.android.settings','bounds':'[0,0][1080,300]','enabled':'true'}
                SubElement(root,'node',dict(attrs,text=title if defect!='wrong-personal' else 'Individual sound fedcba987654'))
                if defect=='app-wide':
                    SubElement(root,'node',dict(attrs,text='Individual sound fedcba987654'))
                if defect=='ordinary-peer':
                    SubElement(root,'node',dict(attrs,text='ntfy messages (high priority)'))
                bar=SubElement(root,'node',dict(attrs,clickable='true'))
                SubElement(bar,'node',dict(attrs,text='Allow notifications'))
                switch=SubElement(bar,'node',dict(attrs,**{'class':'android.widget.Switch','checkable':'true','checked':'true','bounds':'[800,120][1050,250]'}))
                device,taps=self.device(root)
                device.adb=lambda *a:'mCurrentFocus=Window{test u0 com.android.settings/.SubSettings}'
                with patch('ux_device.wait_until',side_effect=self.immediate_poll):
                    if defect=='none': self.assertIs(device.category_switch(title),switch)
                    else:
                        with self.assertRaises(RuntimeError): device.category_switch(title)
                self.assertEqual(taps,[])

    def test_default_category_action_requires_channel_only_transition_and_app_permission(self):
        for defect in ('none','unchanged','wrong-priority','multiple-priorities','permission-denied'):
            with self.subTest(defect=defect):
                root=Element('hierarchy')
                attrs={'package':'com.android.settings','bounds':'[0,0][1080,300]',
                       'enabled':'true'}
                SubElement(root,'node',dict(attrs,text='ntfy messages (default priority)'))
                bar=SubElement(root,'node',dict(attrs,clickable='true',text='Allow notifications'))
                switch=SubElement(bar,'node',dict(attrs,**{'class':'android.widget.Switch',
                    'checkable':'true','checked':'true','bounds':'[800,120][1050,250]'}))
                device,taps=self.device(root)
                initial={1:1,2:2,3:3,4:4,5:4}
                after={'unchanged':initial,'wrong-priority':{**initial,2:0},
                       'multiple-priorities':{**initial,2:0,3:0}}.get(defect,{**initial,3:0})
                def adb(*args):
                    if args==('shell','dumpsys','window'):
                        return 'mCurrentFocus=Window{test u0 com.android.settings/.SubSettings}'
                    if args==('shell','dumpsys','notification','--noredact'):
                        values=after if taps else initial
                        return '\n'.join(['PackagePreferences:',f'  AppSettings: {APP} (10100)',
                            *(f"  NotificationChannel{{mId='ntf-message-{p}', mImportance={v}, mDeleted=false}}"
                              for p,v in values.items()),'Restored without uid:'])
                    if args==('shell','dumpsys','package',APP):
                        granted='false' if taps and defect=='permission-denied' else 'true'
                        return f'android.permission.POST_NOTIFICATIONS: granted={granted}'
                    self.fail('unexpected adb action')
                device.adb=adb
                output=io.StringIO()
                with patch('ux_device.wait_until',side_effect=self.immediate_poll), redirect_stdout(output):
                    if defect=='none': device.disable_default_category(initial)
                    else:
                        with self.assertRaises(RuntimeError): device.disable_default_category(initial)
                self.assertEqual(taps,[switch])
                if defect in ('unchanged','wrong-priority','multiple-priorities'):
                    self.assertIn('OS category transition diagnostic:',output.getvalue())
                    self.assertIn(str(after),output.getvalue())

    def test_dnd_interception_uses_only_exact_fresh_active_record_and_restores_state(self):
        event='QA0000000001'
        key=f'0|{APP}|41|message:1:{event}|10123'
        other=f'0|{APP}|42|message:1:other|10123'
        def record(value, intercept, *, package=APP, importance=3, channel='ntf-message-3'):
            return (f'    NotificationRecord(0x01234567: pkg={package} user=UserHandle{{0}} id=41 '
                    f'tag=message importance={importance} key={value}: Notification(channel={channel}))\n'
                    f'      key={value}\n      mIntercept={intercept}\n'
                    f"      effectiveNotificationChannel=NotificationChannel{{mId='{channel}', mImportance=3}}\n")
        def dump(*records, trailing=''):
            return 'Current Notification Manager state:\n  Notification List:\n'+''.join(records)+'  \n'+trailing
        for defect in ('none','false','archived','duplicate','wrong-priority','wrong-channel','wrong-package','missing-field','duplicate-field','malformed-field','duplicate-key','missing-key'):
            with self.subTest(defect=defect):
                device,_=self.device(Element('hierarchy'))
                mode='0'; commands=[]
                primary=record(key,'true')
                if defect=='false': primary=record(key,'false')
                if defect=='wrong-priority': primary=record(key,'true',importance=2)
                if defect=='wrong-channel': primary=record(key,'true',channel='ntf-message-2')
                if defect=='wrong-package': primary=record(key,'true',package='other.app')
                if defect=='missing-field': primary=primary.replace('      mIntercept=true\n','')
                if defect=='duplicate-field': primary=primary.replace('      mIntercept=true','      mIntercept=true\n      mIntercept=false')
                if defect=='malformed-field': primary=primary.replace('      mIntercept=true','      mIntercept=true\n      mIntercept=unknown')
                report=dump(primary,record(other,'false'),trailing='  Archive:\n    archived '+key+'\n')
                if defect=='archived': report=dump(record(other,'false'),trailing='  Archive:\n'+primary)
                if defect=='duplicate': report=dump(primary,primary)
                def adb(*args):
                    nonlocal mode
                    if args[-2:]==('set_dnd','none'): mode='2';commands.append(args);return ''
                    if args[-2:]==('set_dnd','off'): mode='0';commands.append(args);return ''
                    if args[-2:]==('notification','list'):
                        if defect=='missing-key': return ''
                        return key+'\n'+key if defect=='duplicate-key' else key
                    if args[-2:]==('notification','--noredact'): return report
                    self.fail('unexpected adb action')
                device.adb=adb;device.real_notice=lambda *a:event
                device.preferences=lambda:{'ntf-message-3':('sound',3,'false','channel')}
                device.granted=lambda:True;device.zen=lambda:mode
                with patch('ux_device.wait_until',side_effect=self.immediate_poll),redirect_stdout(io.StringIO()):
                    if defect=='none': device.check_dnd()
                    else:
                        with self.assertRaises(RuntimeError): device.check_dnd()
                self.assertEqual(mode,'0')
                self.assertEqual([a[-1] for a in commands],['none','off'])

    def test_default_sound_reveals_exact_hidden_row_with_bounded_settings_gesture(self):
        settings='com.android.settings'; picker='com.android.providers.media'
        for defect in ('none','unrelated','ambiguous-viewport','missing-sound','ambiguous-sound','disabled-sound','wrong-focus'):
            with self.subTest(defect=defect):
                root=Element('hierarchy');attrs={'package':settings,'bounds':'[0,0][1080,300]','enabled':'true'}
                SubElement(root,'node',dict(attrs,text='ntfy messages (default priority)'))
                bar=SubElement(root,'node',dict(attrs,clickable='true',text='Allow notifications'))
                SubElement(bar,'node',dict(attrs,**{'class':'android.widget.Switch','checkable':'true','checked':'true','bounds':'[800,120][1050,250]'}))
                viewport=SubElement(root,'node',dict(attrs,**{'resource-id':settings+':id/recycler_view','scrollable':'true','bounds':'[0,300][1080,1800]'}))
                if defect=='unrelated': viewport.set('resource-id','other')
                if defect=='ambiguous-viewport': SubElement(root,'node',dict(viewport.attrib))
                device,taps=self.device(root);actions=[];page=settings;chosen=False;saved=False
                old_line="NotificationChannel{mId='ntf-message-3', mImportance=3, mSound=content://settings/system/notification_sound, mBypassDnd=false, mUserLockedFields=0, mDeleted=false}"
                new_line=old_line.replace('content://settings/system/notification_sound','null').replace('mUserLockedFields=0','mUserLockedFields=20')
                old={'ntf-message-3':('content://settings/system/notification_sound',3,'false',old_line)}
                new={'ntf-message-3':('null',3,'false',new_line)}
                def adb(*args):
                    nonlocal page
                    if args==('shell','dumpsys','window'):
                        return 'mCurrentFocus=Window{test u0 '+page+'/.Settings}'
                    if args[:3]==('shell','input','swipe'):
                        actions.append(args)
                        self.assertEqual(args[3:7],('540','1425','540','675'))
                        if defect=='missing-sound': return ''
                        if defect=='wrong-focus': page=APP;return ''
                        if len(actions)==1:
                            row=SubElement(viewport,'node',dict(attrs,text='Sound',bounds='[0,400][1080,500]',enabled=str(defect!='disabled-sound').lower()))
                            if defect=='ambiguous-sound': SubElement(viewport,'node',dict(row.attrib))
                        return ''
                    self.fail('unexpected adb action')
                def tap(node):
                    nonlocal page,chosen,saved
                    taps.append(node)
                    text=node.get('text')
                    if text=='Sound':
                        root.clear();page=picker
                        for value in ('None','OK'): SubElement(root,'node',dict(attrs,package=picker,text=value))
                    elif text=='None': chosen=True
                    elif text=='OK':
                        self.assertTrue(chosen);saved=True
                    else: self.fail('unexpected tap')
                device.adb=adb;device.tap=tap;device.preferences=lambda:new if saved else old
                device.granted=lambda:True;device.zen=lambda:'0'
                with patch('ux_device.wait_until',side_effect=self.immediate_poll),redirect_stdout(io.StringIO()):
                    if defect=='none': self.assertEqual(device.select_default_silence(),new)
                    else:
                        with self.assertRaises(RuntimeError): device.select_default_silence()
                if defect=='none':
                    self.assertEqual([n.get('text') for n in taps],['Sound','None','OK'])
                    self.assertEqual(len(actions),1)
                else:
                    self.assertEqual(taps,[])
                    self.assertLessEqual(len(actions),3)
                    if defect in ('unrelated','ambiguous-viewport'): self.assertFalse(actions)
                    if defect=='missing-sound': self.assertEqual(len(actions),3)

    def test_denied_permission_ui_requires_settled_denial_and_actual_feedback(self):
        for defect in ('none','not-revoked','flags-not-applied','lost-denial','no-inbox','missing-feedback','new-notification','changed-during-test'):
            with self.subTest(defect=defect):
                root=Element('hierarchy')
                attrs={'package':APP,'bounds':'[0,0][1080,300]','enabled':'true'}
                def node(text,clickable=False):
                    return SubElement(root,'node',dict(attrs,text=text,clickable=str(clickable).lower()))
                inbox,menu,settings=node('Inbox'),node('Menu',True),node('Settings',True)
                connection,denied,test=node('Notification connection'),node('Android notifications disabled'),node('Test notification',True)
                feedback=node('Allow pulse notifications in Android settings.')
                device,taps=self.device(root)
                granted=True
                flags={'USER_SET','USER_SENSITIVE_WHEN_DENIED'}
                started=False
                stopped=False
                commands=[]
                permission='android.permission.POST_NOTIFICATIONS'
                def adb(*args):
                    nonlocal granted,started,stopped
                    commands.append(args)
                    if args==('shell','dumpsys','package',APP):
                        if defect=='changed-during-test' and test in taps: granted=True
                        return permission+': granted='+str(granted).lower()+', flags=[ '+'|'.join(sorted(flags))+']'
                    if args[:4]==('shell','pm','revoke',APP):
                        if defect!='not-revoked': granted=False
                    elif args[:4]==('shell','pm','set-permission-flags',APP):
                        if defect!='flags-not-applied': flags.update(v.upper().replace('-','_') for v in args[5:])
                    elif args[:4]==('shell','pm','clear-permission-flags',APP):
                        flags.difference_update(v.upper().replace('-','_') for v in args[5:])
                    elif args[:4]==('shell','pm','grant',APP): granted=True
                    elif args==('shell','am','force-stop',APP): stopped=True
                    elif args==('shell','am','start','-W','-n',device.activity):
                        # Hypothetical no-UI outcome until a clean relaunch in
                        # a settled denied state; the device cause isn't proven.
                        started=stopped and 'USER_FIXED' in flags
                        if defect=='lost-denial': granted=True
                    elif args==('shell','cmd','notification','list'):
                        return APP+':test:unexpected' if defect=='new-notification' and test in taps else ''
                    elif args==('shell','dumpsys','window'):
                        return 'mCurrentFocus=Window{test u0 '+APP+'/.MainActivity}'
                    else: self.fail('unexpected adb action')
                    return ''
                device.adb=adb
                def nodes():
                    if not started or defect=='no-inbox': return []
                    if test in taps: return [connection,denied,test] if defect=='missing-feedback' else [connection,denied,test,feedback]
                    if settings in taps: return [connection,denied,test]
                    if menu in taps: return [settings]
                    return [inbox,menu]
                device.nodes=nodes
                device.ui_dump_status=lambda:'no idle state' if defect=='no-inbox' else 'fixture'
                output=io.StringIO()
                with patch('ux_device.wait_until',side_effect=self.immediate_poll), redirect_stdout(output):
                    if defect=='none': device.check_denied_permission_ui()
                    else:
                        with self.assertRaises(RuntimeError): device.check_denied_permission_ui()
                self.assertTrue(granted)
                self.assertEqual(flags,{'USER_SET','USER_SENSITIVE_WHEN_DENIED'})
                if defect=='none':
                    self.assertEqual(taps,[menu,settings,test])
                    self.assertIn(('shell','am','force-stop',APP),commands)
                elif defect in ('not-revoked','flags-not-applied','lost-denial','no-inbox'):
                    self.assertEqual(taps,[])
                if defect=='no-inbox':
                    self.assertIn("'dump_status': 'no idle state'",output.getvalue())
                    self.assertIn("'focused_app': True",output.getvalue())
                    self.assertIn('Restart launch diagnostic:',output.getvalue())

    def test_message_channel_states_are_package_scoped_and_fail_closed(self):
        def row(priority,importance):
            return f"  NotificationChannel{{mId='ntf-message-{priority}', mName=fixture, mImportance={importance}, mDeleted=false}}"
        def report(*rows,duplicate=False):
            return '\n'.join(['PackagePreferences:',
                '  AppSettings: io.github.abr797.pulse (10100)',*rows,
                '  AppSettings: official.zulip (10101)',row(3,4),row(1,1),
                *(['  AppSettings: io.github.abr797.pulse (10102)',row(3,3)] if duplicate else []),
                'Restored without uid:', '  AppSettings: io.github.abr797.pulse (UNKNOWN_UID)',row(3,4)])
        before=report(row(2,2),row(3,3),row(4,4))
        after=report(row(2,2),row(3,0),row(4,4))
        self.assertEqual(message_channel_states(before),{1:None,2:2,3:3,4:4,5:None})
        self.assertEqual(message_channel_states(after),{**message_channel_states(before),3:0})
        for malformed in (report(row(2,2),row(3,3),row(4,4),row(4,2)),
                          report(row(2,2),row(3,3),row(4,4),row(4,4)),
                          report(row(2,2),row(3,3),row(4,'unknown')),
                          report(row(2,2),row(3,3),duplicate=True),
                          before.replace('Restored without uid:','Other:'),
                          before.replace('io.github.abr797.pulse (10100)','unrelated.app (10100)')):
            with self.subTest(malformed=malformed):
                with self.assertRaises(RuntimeError): message_channel_states(malformed)

    def test_sound_change_is_exactly_scoped_and_preserves_importance(self):
        def row(id,sound,importance=3,locked=0,bypass='false'):
            return f"NotificationChannel{{mId='{id}', mImportance={importance}, mSound={sound}, mBypassDnd={bypass}, mUserLockedFields={locked}, mDeleted=false}}"
        def report(*rows):
            return channel_preferences('PackagePreferences:\n  AppSettings: '+APP+' (10100)\n'+'\n'.join(rows)+'\nRestored without uid:')
        old=report(row('ntf-message-3','content://settings/system/notification_sound'),row('ntf-message-2','null',2),row('ntf-service','null',2))
        good=report(row('ntf-message-3','null',locked='20'),row('ntf-message-2','null',2),row('ntf-service','null',2))
        self.assertTrue(sound_transition(old,good))
        self.assertFalse(sound_transition(old,old))
        for bad in (report(row('ntf-message-3','null',2),row('ntf-message-2','null',2),row('ntf-service','null',2)),
                    report(row('ntf-message-3','null',locked='20',bypass='true'),row('ntf-message-2','null',2),row('ntf-service','null',2)),
                    report(row('ntf-message-3','null',locked='21'),row('ntf-message-2','null',2),row('ntf-service','null',2)),
                    report(row('ntf-message-3','null',locked='20'),row('ntf-message-2','null',2))):
            self.assertFalse(sound_transition(old,bad))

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

    def test_wait_accepts_leaf_element(self):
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
