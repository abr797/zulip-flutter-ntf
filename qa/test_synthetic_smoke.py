"""QA harness regressions; no device, credentials, or network required."""
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock
import xml.etree.ElementTree as ET


class LoginSelectorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "fixture.json"
            path.write_text(json.dumps({"login": {
                "email": "qa@example.invalid", "api_key": "test-placeholder"}}))
            script = Path(__file__).with_name("synthetic_smoke.py")
            with patch.object(sys, "argv", [str(script), "test", str(path)]):
                module = runpy.run_path(str(script))
                cls.select = staticmethod(module["login_fields"])
                cls.smoke = staticmethod(module["smoke"])

    def form(self, marks=("false", "true")):
        pkg = "io.github.abr797.pulse"
        def entry(kind, **attrs):
            return ET.Element("node", {"package": pkg, "class": kind, **attrs})
        return [
            entry("android.widget.Button", clickable="true", text="Log in"),
            entry("android.widget.Button", clickable="true", text="Hide password"),
            entry("android.widget.EditText", bounds="[10,120][300,170]", password=marks[0]),
            entry("android.widget.EditText", bounds="[10,180][300,230]", password=marks[1]),
        ]

    def test_password_attribute(self):
        form = self.form()
        self.assertEqual(self.select(form), form[2:])

    def test_no_accessibility_labels_or_password_attribute(self):
        form = self.form(("false", "false"))
        self.assertEqual(self.select(list(reversed(form))), form[2:])

    def test_wrong_form(self):
        self.assertIsNone(self.select(self.form()[1:]))

    def test_ambiguous_fields(self):
        form = self.form()
        self.assertIsNone(self.select(form + [form[-1]]))
        self.assertIsNone(self.select(self.form(("true", "false"))))

    def test_no_back_key_before_actual_login_submission(self):
        globals_ = self.smoke.__globals__
        adb = Mock(return_value="")
        tap = Mock()
        class StopAfterSubmit(Exception):
            pass
        def visible(label, *_):
            if label == "Inbox":
                raise StopAfterSubmit()
        with patch.dict(globals_, {"adb": adb, "tap": tap,
                "visible": visible, "button": lambda label: label,
                "wait_for": lambda *args: "realm URL", "field": Mock()}):
            with self.assertRaises(StopAfterSubmit):
                self.smoke()
        self.assertEqual(tap.call_args.args, ("Log in",))
        self.assertFalse(any("keyevent" in c.args for c in adb.call_args_list))

    def test_wrong_package(self):
        form = self.form()
        form[-1].set("package", "other.app")
        self.assertIsNone(self.select(form))


if __name__ == "__main__":
    unittest.main()
