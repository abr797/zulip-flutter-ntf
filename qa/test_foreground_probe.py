"""Fixture regression: count only the exact disposable-app service and notice."""
import unittest
from foreground_probe import parse_state

SERVICE = '  * ServiceRecord{abc u0 io.github.abr797.pulse/com.zulip.flutter.ntf.NtfSubscriberService}\n    isForeground=true foregroundId=5133395\n'
OTHER = '  * ServiceRecord{def u0 other/other.Service}\n    isForeground=true\n'
NOTICE = '0|io.github.abr797.pulse|5133395|null|10101\n'

class ForegroundProbeTest(unittest.TestCase):
    def test_exact(self): self.assertEqual(parse_state(SERVICE, NOTICE),(True,True,True))
    def test_other(self): self.assertEqual(parse_state(OTHER,'0|other|5133395|null|1'),(False,False,False))
    def test_service_but_no_notice(self): self.assertEqual(parse_state(SERVICE,''),(True,True,False))
    def test_no_foreground_false_positive(self):
        self.assertEqual(parse_state(SERVICE.replace('isForeground=true','isForeground=false')+OTHER,NOTICE),(True,False,True))
    def test_tagged_message_not_service(self):
        self.assertEqual(parse_state(SERVICE,NOTICE.replace('|null|','|ntf-message:synthetic|')),(True,True,False))

if __name__ == '__main__': unittest.main()
