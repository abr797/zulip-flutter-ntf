import unittest
from xml.etree.ElementTree import Element
from managed_smoke import is_realm_header, notification_target, pending_intent_state


def label(node):
    return ' '.join((node.get('text',''), node.get('content-desc',''), node.get('hint',''))).strip()


class ManagedSelectorTest(unittest.TestCase):
    def node(self, value, package='com.zulipmobile', kind='android.view.View'):
        return Element('node', {'package':package,'class':kind,'content-desc':value})

    def test_exact_observed_header(self):
        self.assertTrue(is_realm_header(self.node('Exception: Could not decompress image.\nQA Managed'),label))

    def test_header_without_avatar_error(self):
        self.assertTrue(is_realm_header(self.node('QA Managed'),label))

    def test_other_nodes_rejected(self):
        for node in [self.node(''), self.node('QA Managed Other'), self.node('Other QA Managed'),
                     self.node('QA Managed','com.android.systemui'), self.node('QA Managed',kind='android.widget.Button')]:
            self.assertFalse(is_realm_header(node,label))


class TapDiagnosticTest(unittest.TestCase):
    def node(self, text, bounds, desc='', package='com.android.systemui'):
        return Element('node', {'package':package,'text':text,'bounds':bounds,'content-desc':desc})

    def test_select_text_over_large_parent(self):
        title=self.node('QA bridge 101 1','[10,40][110,60]')
        parent=self.node('','[0,0][300,500]',desc='QA bridge 101 1')
        other=self.node('QA bridge 101 1','[1,2][3,4]',package='com.zulipmobile')
        self.assertIs(notification_target([parent,other,title],'QA bridge 101 1',label),title)

    def test_reject_partial_and_bad_bounds(self):
        self.assertIsNone(notification_target([self.node('QA bridge 101 10','[1,1][2,2]'),
            self.node('QA bridge 101 1','[0,0][0,0]')],'QA bridge 101 1',label))

    def test_accept_exact_bridge_body_with_sender_prefix(self):
        marker='QA bridge 101 1'
        body=self.node('**QA Sender:** '+marker,'[10,40][110,60]')
        unrelated=self.node('**QA Sender:** QA bridge 101 10','[1,1][2,2]')
        self.assertIs(notification_target([unrelated,body],marker,label),body)

    def test_pending_intent_state_scoped(self):
        rec='NotificationRecord(com.zulipmobile ntf-message:'+('a'*64)+':QA0000000001)\n  contentIntent=PendingIntent{abc}\n'
        self.assertEqual(pending_intent_state(rec,'QA0000000001'),'present')
        self.assertEqual(pending_intent_state(rec.replace('PendingIntent{abc}','null'),'QA0000000001'),'absent')
        self.assertEqual(pending_intent_state(rec,'QA0000000002'),'record_missing')


if __name__ == '__main__': unittest.main()
