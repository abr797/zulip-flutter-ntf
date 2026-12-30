import unittest
from native_instrumentation import executed_tests, CLASSES


class NativeInstrumentationTest(unittest.TestCase):
    def test_exact_status_not_just_success_exit(self):
        cls='Fixture'
        def record(method,code):
            return f'INSTRUMENTATION_STATUS: class={cls}\nINSTRUMENTATION_STATUS: test={method}\nINSTRUMENTATION_STATUS_CODE: {code}\n'
        accepted=record('one',1)+record('one',0)+record('two',1)+record('two',0)+'OK (2 tests)\nINSTRUMENTATION_CODE: -1\n'
        self.assertEqual(executed_tests(accepted,cls,('one','two')),['one','two'])
        for bad in (accepted.replace('CODE: 0','CODE: -3',1),accepted.replace('test=two','test=one'),
                    accepted.replace('class=Fixture','class=Wrong'),accepted.replace('CODE: -1','CODE: 0'),
                    record('one',1)+record('one',0)+'INSTRUMENTATION_CODE: -1\n'):
            with self.assertRaises(RuntimeError): executed_tests(bad,cls,('one','two'))

    def test_exact_existing_test_count(self):
        self.assertEqual(len(CLASSES),5)
        self.assertEqual(sum(map(len,CLASSES.values())),13)


if __name__=='__main__': unittest.main()
