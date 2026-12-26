"""QA harness regressions; no device, credentials, or network required."""
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch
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
                cls.select = staticmethod(runpy.run_path(str(script))["login_fields"])

    def form(self, marks=("false", "true")):
        pkg = "com.zulipmobile"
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

    def test_wrong_package(self):
        form = self.form()
        form[-1].set("package", "other.app")
        self.assertIsNone(self.select(form))


if __name__ == "__main__":
    unittest.main()
