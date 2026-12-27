import unittest
from xml.etree.ElementTree import Element
from managed_smoke import is_realm_header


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


if __name__ == '__main__': unittest.main()
