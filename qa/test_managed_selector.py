import unittest
import managed_smoke
import subprocess
from xml.etree.ElementTree import Element
from managed_smoke import is_realm_header, notification_target, pending_intent_state, exact_app_pids, display_size, pending_activity_state, interaction_delta, notification_body, focused_window, other_click_counts


def label(node):
    return ' '.join((node.get('text',''), node.get('content-desc',''), node.get('hint',''))).strip()


class ManagedSelectorTest(unittest.TestCase):
    def node(self, value, package='io.github.abr797.pulse', kind='android.view.View', bounds='[30,100][600,180]'):
        return Element('node', {'package':package,'class':kind,'content-desc':value,'bounds':bounds})

    def test_exact_observed_header(self):
        self.assertTrue(is_realm_header(self.node('Exception: Could not decompress image.\nQA Managed'),label))

    def test_run22_image_view_header(self):
        node=self.node('QA Managed',kind='android.widget.ImageView')
        self.assertTrue(is_realm_header(node,label))
        self.assertIs(managed_smoke.realm_header([self.node('Inbox'),node],label),node)

    def test_invalid_or_ambiguous_header_is_not_a_tap_target(self):
        node=self.node('QA Managed',kind='android.widget.ImageView')
        self.assertIsNone(managed_smoke.realm_header([node,self.node('QA Managed')],label))
        for bounds in ('','[0,0][0,0]','[-5,20][40,60]','[50,40][30,60]'):
            self.assertFalse(is_realm_header(self.node('QA Managed',bounds=bounds),label))

    def test_header_without_avatar_error(self):
        self.assertTrue(is_realm_header(self.node('QA Managed'),label))

    def test_other_nodes_rejected(self):
        for node in [self.node(''), self.node('QA Managed Other'), self.node('Other QA Managed'),
                     self.node('QA Managed','com.android.systemui'), self.node('QA Managed',kind='android.widget.Button')]:
            self.assertFalse(is_realm_header(node,label))


class TapDiagnosticTest(unittest.TestCase):
    def node(self, text, bounds, desc='', package='com.android.systemui'):
        return Element('node', {'package':package,'text':text,'bounds':bounds,'content-desc':desc,'clickable':'true'})

    def test_actionable_negative_uses_exact_row_geometry(self):
        marker='QA negative wrong-account'
        row=self.node('', '[42,741][1038,1032]'); row.set('resource-id',managed_smoke.ROW_ID)
        body=self.node(marker,'[671,867][1006,918]'); row.append(body)
        other=self.node('', '[42,1040][1038,1330]'); other.set('resource-id',managed_smoke.ROW_ID)
        other.append(self.node('QA negative wrong','[671,1100][1006,1190]'))
        nodes=list(row.iter('node'))+list(other.iter('node'))
        self.assertEqual(managed_smoke.notice_geometry(nodes,marker,label,(1080,1920)),
                         ((42,741,1038,1032),(671,867,1006,918),(540,892)))
        self.assertIsNone(managed_smoke.notice_geometry(nodes,'QA negative malformed',label,(1080,1920)))

    def test_file_presence_requires_real_clean_remote_exit(self):
        def result(code,out=b'',err=b''): return subprocess.CompletedProcess(['adb'],code,out,err)
        self.assertTrue(managed_smoke.file_presence(result(0)))
        self.assertFalse(managed_smoke.file_presence(result(1)))
        for r in (result(1,err=b'device offline'),result(2),result(0,out=b'unexpected')):
            with self.assertRaises(managed_smoke.QaBlocked):
                managed_smoke.file_presence(r)

    def test_remote_cat_failure_is_not_encrypted_record(self):
        good=b'\x00'*64
        self.assertEqual(managed_smoke.ciphertext_bytes(subprocess.CompletedProcess(['adb'],0,good,b'')),good)
        for r in (subprocess.CompletedProcess(['adb'],1,b'cat: no such file or directory',b''),
                  subprocess.CompletedProcess(['adb'],0,b'',b'cat: no such file or directory'),
                  subprocess.CompletedProcess(['adb'],0,b'\x00'*28,b'')):
            with self.assertRaises(managed_smoke.QaBlocked):
                managed_smoke.ciphertext_bytes(r)

    def test_select_text_over_large_parent(self):
        title=self.node('QA bridge 101 1','[10,40][110,60]')
        parent=self.node('','[0,0][300,500]',desc='QA bridge 101 1')
        other=self.node('QA bridge 101 1','[1,2][3,4]',package='io.github.abr797.pulse')
        self.assertIs(notification_target([parent,other,title],'QA bridge 101 1',label),title)

    def test_reject_partial_and_bad_bounds(self):
        self.assertIsNone(notification_target([self.node('QA bridge 101 10','[1,1][2,2]'),
            self.node('QA bridge 101 1','[0,0][0,0]')],'QA bridge 101 1',label))

    def test_accept_exact_bridge_body_with_sender_prefix(self):
        marker='QA bridge 101 1'
        body=self.node('**QA Sender:** '+marker,'[10,40][110,60]')
        unrelated=self.node('**QA Sender:** QA bridge 101 10','[1,1][2,2]')
        self.assertIs(notification_target([unrelated,body],marker,label),body)

    def test_click_nearest_actual_row_not_nonclickable_text_or_shade(self):
        marker='QA bridge 101 1'
        body=self.node('**QA Sender:** '+marker,'[20,70][190,95]')
        body.set('clickable','false')
        row=self.node('','[10,40][220,120]'); row.set('clickable','true'); row.append(body)
        shade=self.node('','[0,0][300,500]'); shade.set('clickable','true'); shade.append(row)
        self.assertIs(notification_target(list(shade.iter('node')),marker,label),row)
        self.assertIsNone(notification_target([body],marker,label))

    def test_reject_broad_shade_with_other_notification(self):
        body=self.node('**QA Sender:** QA bridge 101 1','[20,70][190,95]'); body.set('clickable','false')
        other=self.node('**QA Sender:** QA bridge 102 2','[20,130][190,155]'); other.set('clickable','false')
        shade=self.node('','[0,0][300,500]'); shade.append(body); shade.append(other)
        self.assertIsNone(notification_target(list(shade.iter('node')),'QA bridge 101 1',label))

    def test_click_exact_body_inside_row_only(self):
        marker='QA bridge 101 1'
        row=self.node('','[10,40][220,120]')
        body=self.node('**QA Sender:** '+marker,'[20,70][190,95]')
        row.append(body)
        self.assertIs(notification_body(row,marker),body)
        row.append(self.node(marker,'[20,80][190,110]'))
        self.assertIsNone(notification_body(row,marker))
        row.remove(body)
        row[0].set('bounds','[1,10][100,110]')
        self.assertIsNone(notification_body(row,marker))

    def test_actual_geometry_rejects_overlapping_rows(self):
        marker='QA bridge 101 1'
        row=self.node('', '[42,741][1038,1032]')
        row.set('resource-id','com.android.systemui:id/expandableNotificationRow')
        body=self.node('**QA Sender:** '+marker,'[671,867][1006,918]')
        body.set('clickable','false'); row.append(body)
        other=self.node('', '[42,850][1038,1100]')
        other.set('resource-id','com.android.systemui:id/expandableNotificationRow')
        self.assertIsNone(managed_smoke.notice_geometry([row,body,other],marker,label,(1080,1920)))
        other.set('bounds','[42,1032][1038,1300]')
        self.assertEqual(managed_smoke.notice_geometry([row,body,other],marker,label,(1080,1920)),
                         ((42,741,1038,1032),(671,867,1006,918),(540,892)))

    def test_collapsed_group_requires_header_expand_before_clicking_child(self):
        marker='QA bridge 101 1'
        summary=self.node('', '[42,741][1038,1032]'); summary.set('resource-id',managed_smoke.ROW_ID)
        child=self.node('', '[42,867][1038,918]'); child.set('resource-id',managed_smoke.ROW_ID); child.set('clickable','false')
        body=self.node(marker,'[671,867][1006,918]'); body.set('clickable','false'); child.append(body)
        sibling=self.node('', '[42,939][1038,990]'); sibling.set('resource-id',managed_smoke.ROW_ID); sibling.set('clickable','false')
        expand=self.node('', '[930,760][1000,812]',desc='Expand'); expand.set('resource-id','android:id/expand_button')
        summary.extend([expand,child,sibling])
        candidates=list(summary.iter('node'))
        self.assertIsNone(managed_smoke.notice_geometry(candidates,marker,label,(1080,1920)))
        self.assertEqual(managed_smoke.group_expand_geometry(candidates,marker,(1080,1920)),
                         ((42,741,1038,1032),(42,867,1038,918),(930,760,1000,812),(965,786)))
        # Compact children can advertise clickable even if the group intercepts.
        child.set('clickable','true')
        self.assertIsNone(managed_smoke.notice_geometry(candidates,marker,label,(1080,1920)))
        self.assertIsNotNone(managed_smoke.group_expand_geometry(candidates,marker,(1080,1920)))
        expand.set('clickable','false')
        self.assertIsNone(managed_smoke.notice_geometry(candidates,marker,label,(1080,1920)))
        self.assertIsNone(managed_smoke.group_expand_geometry(candidates,marker,(1080,1920)))
        expand.set('clickable','true')
        expand.set('content-desc','unknown')
        self.assertIsNone(managed_smoke.notice_geometry(candidates,marker,label,(1080,1920)))
        expand.set('content-desc','Collapse')
        self.assertIsNone(managed_smoke.group_expand_geometry(candidates,marker,(1080,1920)))
        child.set('clickable','true'); child.set('bounds','[42,813][1038,950]'); sibling.set('bounds','[42,955][1038,1030]')
        body.set('bounds','[150,850][800,900]')
        self.assertEqual(managed_smoke.notice_geometry(candidates,marker,label,(1080,1920)),
                         ((42,813,1038,950),(150,850,800,900),(540,875)))
        self.assertIsNone(managed_smoke.group_expand_geometry(candidates,marker,(1080,1920)))

    def test_actual_run17_header_button_edge_overlap_but_center_safe(self):
        marker='QA bridge 101 1'
        for top,expected in [(741,(945,814)),(610,(945,683))]:
            summary=self.node('',f'[42,{top}][1038,{top+291}]'); summary.set('resource-id',managed_smoke.ROW_ID)
            child=self.node('',f'[42,{top+126}][1038,{top+177}]'); child.set('resource-id',managed_smoke.ROW_ID); child.set('clickable','false')
            body=self.node(marker,f'[671,{top+126}][1006,{top+177}]'); child.append(body)
            sibling=self.node('',f'[42,{top+198}][1038,{top+249}]'); sibling.set('resource-id',managed_smoke.ROW_ID)
            expand=self.node('',f'[852,{top}][1038,{top+147}]',desc='Expand'); expand.set('resource-id','android:id/expand_button')
            summary.extend([expand,child,sibling]); nodes=list(summary.iter('node'))
            self.assertEqual(managed_smoke.group_expand_geometry(nodes,marker,(1080,1920))[-1],expected)
            expand.set('bounds',f'[852,{top+120}][1038,{top+220}]')
            self.assertIsNone(managed_smoke.group_expand_geometry(nodes,marker,(1080,1920)))

    def test_clear_all_requires_exact_visible_systemui_footer(self):
        button=self.node('Clear all','[800,1400][1030,1500]',desc='Clear all notifications')
        button.set('resource-id','com.android.systemui:id/dismiss_text')
        self.assertEqual(managed_smoke.clear_all_geometry([button],(1080,1920)),(800,1400,1030,1500))
        button.set('resource-id','other:id/dismiss_text')
        self.assertIsNone(managed_smoke.clear_all_geometry([button],(1080,1920)))

    def test_selected_personal_notice_uses_exact_leaf_not_neighbor(self):
        marker='QA personal 102 first-high'
        row=self.node('', '[30,100][600,200]')
        row.set('resource-id',managed_smoke.ROW_ID); row.set('clickable','true')
        row.append(self.node('**QA Sender:** '+marker,'[60,130][580,170]'))
        peer=self.node('', '[30,210][600,320]')
        peer.set('resource-id',managed_smoke.ROW_ID);peer.set('clickable','true')
        peer.append(self.node('**QA Sender:** QA personal 101 first-high','[60,240][580,280]'))
        nodes=list(row.iter('node'))+list(peer.iter('node'))
        geom=managed_smoke.notice_geometry(nodes,marker,label,(1080,1920))
        self.assertIsNotNone(geom)
        self.assertEqual(geom[0],(30,100,600,200))
        duplicate=self.node('', '[30,330][600,420]')
        duplicate.set('resource-id',managed_smoke.ROW_ID);duplicate.set('clickable','true')
        duplicate.append(self.node('**QA Sender:** '+marker,'[60,350][580,380]'))
        self.assertIsNone(managed_smoke.notice_geometry(nodes+list(duplicate.iter('node')),marker,label,(1080,1920)))

    def test_exact_package_process_ownership(self):
        self.assertEqual(managed_smoke.exact_package_uid('package:io.github.abr797.pulse uid:10123\n'),10123)
        self.assertIsNone(managed_smoke.exact_package_uid('package:io.github.abr797.pulse.fake uid:10123\n'))
        self.assertEqual(managed_smoke.exact_process_uid('Name: io.github.abr797.pulse\nUid:\t10123\t10123\t10123\t10123\n'),10123)
        self.assertIsNone(managed_smoke.exact_process_uid('Uid:\t0\t0\t0\t0\n'))
        self.assertIsNone(managed_smoke.exact_process_uid('Uid:\t10123\t0\t0\t0\n'))

    def test_geometry_rejects_two_separate_exact_markers(self):
        marker='QA bridge 101 1'
        row=self.node('', '[42,741][1038,1032]'); row.set('resource-id',managed_smoke.ROW_ID)
        body=self.node(marker,'[671,867][1006,918]'); body.set('clickable','false'); row.append(body)
        other=self.node('', '[42,1040][1038,1330]'); other.set('resource-id',managed_smoke.ROW_ID)
        other_body=self.node(marker,'[671,1160][1006,1210]'); other_body.set('clickable','false'); other.append(other_body)
        self.assertIsNone(managed_smoke.notice_geometry([row,body,other,other_body],marker,label,(1080,1920)))

    def test_geometry_rejects_clipped_or_non_systemui_row(self):
        marker='QA bridge 101 1'
        row=self.node('', '[42,741][1038,2032]')
        row.set('resource-id','com.android.systemui:id/expandableNotificationRow')
        body=self.node(marker,'[671,867][1006,918]'); row.append(body)
        body.set('clickable','false')
        self.assertIsNone(managed_smoke.notice_geometry([row,body],marker,label,(1080,1920)))
        row.set('bounds','[42,741][1038,1032]'); row.set('resource-id','other')
        self.assertIsNone(managed_smoke.notice_geometry([row,body],marker,label,(1080,1920)))

    def test_other_click_classifies_known_service_and_message_without_keys(self):
        target='0|io.github.abr797.pulse|5133382|ntf-message:'+'a'*64+':QA0000000001|10001'
        service='0|io.github.abr797.pulse|100|null|10001'
        other=target.replace('QA0000000001','QA0000000002')
        report='\n'.join('NotificationClicker CLICK '+key for key in (target,service,other))
        self.assertEqual(managed_smoke.other_click_categories('',report,target,{service:'ntf-service',other:'ntf-message'}),
                         {'ntf-service':1,'ntf-message':1,'other-app-owned':0,'other-app':0})

    def test_channel_categories_match_only_exact_keys_and_never_expose_them(self):
        a='0|io.github.abr797.pulse|123|null|10001'
        b='0|io.github.abr797.pulse|456|ntf-message:synthetic|10001'
        report=f'NotificationRecord(key={a})\n  channel=ntf-service\nNotificationRecord(key={b})\n  channel=ntf-message-2\n'
        self.assertEqual(managed_smoke.active_notice_categories(report,[a,b]),{a:'ntf-service',b:'ntf-message'})
        self.assertEqual(managed_smoke.active_notice_categories(report,['unrelated']),{})

    def test_adb_failure_classification_does_not_echo_output(self):
        for output,expected in [('kill: 123: Operation not permitted','permission-denied'),
                                ('run-as: package not debuggable','not-debuggable'),
                                ('kill: 123: No such process','process-missing'),
                                ('ps: bad option','command-unsupported'),('private synthetic details','unclassified')]:
            error=subprocess.CalledProcessError(1,['adb'],output=output)
            self.assertEqual(managed_smoke.adb_failure_kind(error),expected)

    def test_focus_reports_only_category(self):
        self.assertEqual(focused_window('  mCurrentFocus=Window{abc u0 NotificationShade}'),'systemui')
        self.assertEqual(focused_window('mCurrentFocus=Window{abc u0 io.github.abr797.pulse/.MainActivity}'),'app')
        self.assertEqual(focused_window('mCurrentFocus=Window{abc u0 com.android.launcher3/.Launcher}'),'launcher')
        self.assertEqual(focused_window('mCurrentFocus=null'),'unreported')

    def test_other_click_counts_distinguish_own_service(self):
        target='0|io.github.abr797.pulse|123|ntf-message:synthetic|10001'
        prefix='NotificationClicker CLICK '
        old=prefix+'0|io.github.abr797.pulse|1|service|10001'
        after='\n'.join([old,prefix+target,old,prefix+'0|other.app|2|tag|10002'])
        self.assertEqual(other_click_counts(old,after,target),{'other_app_owned_clicks':1,'other_clicks':1})

    def test_cold_process_pid_parser_exact_package(self):
        report='PID NAME\n1 io.github.abr797.pulse\n42 io.github.abr797.pulse\n43 io.github.abr797.pulse:other\n44 io.github.abr797.pulse.fake\n45 system_server\nnot-a-pid io.github.abr797.pulse\n'
        self.assertEqual(exact_app_pids(report),[42])
        self.assertEqual(exact_app_pids('PID NAME\n43 io.github.abr797.pulse:other'),[])

    def test_display_size_uses_override(self):
        self.assertEqual(display_size('Physical size: 1080x1920\nOverride size: 720x1280\n'),(720,1280))
        with self.assertRaises(RuntimeError): display_size('not a size')

    def test_pending_activity_state_scoped(self):
        event='QA0000000001'
        record='  #0: PendingIntentRecord{abc io.github.abr797.pulse startActivity}\n requestIntent=act=android.intent.action.VIEW dat=zulip://notification/ntf/'+('a'*64)+'/'+event+'\n sent=false canceled=false\n'
        self.assertEqual(pending_activity_state(record,event),{'sent':'false','canceled':'false'})
        self.assertEqual(pending_activity_state(record.replace('sent=false','sent=true'),event)['sent'],'true')
        self.assertEqual(pending_activity_state(record,'QA0000000002')['sent'],'record_missing')

    def test_interaction_log_fresh_exact_key_only(self):
        key='0|io.github.abr797.pulse|5133382|ntf-message:'+'a'*64+':QA0000000001|10001'
        other=key.replace('QA0000000001','QA0000000002')
        old='12:00 NotificationClicker CLICK '+key
        fresh=['BUFFER NotifInteractionLog', old,
               '12:02 NotificationClicker CLICK '+key,
               '12:02 NotifActivityStarter (1/5) onNotificationClicked: '+key,
               '12:02 NotifActivityStarter (2/5) handleNotificationClickAfterKeyguardDismissed: '+key,
               '12:02 NotifActivityStarter (5/5) Started intent redacted for notification '+other+' with result code 99',
               '12:02 NotifActivityStarter (5/5) Started intent redacted for notification '+key+' with result code 3']
        self.assertEqual(interaction_delta(old,'\n'.join(fresh),key),
            {'buffer_observed':True,'clicks':1,'stages':[1,2,5],'results':[3],'ignored':0,'unscoped_send_errors':0})
        self.assertEqual(interaction_delta(old,old,key)['clicks'],0)

    def test_expansion_requires_observed_interaction_buffer_and_no_fresh_click(self):
        key='0|io.github.abr797.pulse|123|ntf-message:synthetic|10001'
        before='BUFFER NotifInteractionLog'
        managed_smoke.verify_selection_interactions(before,before,key,True)
        for unavailable in ('', 'unexpected output'):
            with self.assertRaises(managed_smoke.QaBlocked):
                managed_smoke.verify_selection_interactions(before,unavailable,key,True)
            with self.assertRaises(managed_smoke.QaBlocked):
                managed_smoke.verify_selection_interactions(unavailable,before,key,True)
        for click in ('NotificationClicker CLICK '+key,
                      'NotificationClicker CLICK 0|io.github.abr797.pulse|1|service|10001',
                      'NotifActivityStarter (1/5) onNotificationClicked: '+key):
            with self.assertRaises(RuntimeError):
                managed_smoke.verify_selection_interactions(before,before+'\n'+click,key,True)

    def test_interaction_ignore_and_unscoped_send_errors(self):
        key='exact synthetic key'
        trace=interaction_delta('', 'BUFFER NotifInteractionLog\nNotificationClicker Ignoring click on '+key+'; menu is visible\nNotifActivityStarter Sending contentIntentFailed: synthetic',key)
        self.assertEqual(trace['ignored'],1)
        self.assertEqual(trace['unscoped_send_errors'],1)
        self.assertEqual(trace['stages'],[])

    def test_pending_intent_state_scoped(self):
        rec='NotificationRecord(io.github.abr797.pulse ntf-message:'+('a'*64)+':QA0000000001)\n  contentIntent=PendingIntent{abc}\n'
        self.assertEqual(pending_intent_state(rec,'QA0000000001'),'present')
        self.assertEqual(pending_intent_state(rec.replace('PendingIntent{abc}','null'),'QA0000000001'),'absent')
        self.assertEqual(pending_intent_state(rec,'QA0000000002'),'record_missing')


if __name__ == '__main__': unittest.main()
