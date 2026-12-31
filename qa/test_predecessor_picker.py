"""Host diagnostic seam checks, not observed device shapes or acceptance."""
import contextlib
import io
import unittest
import xml.etree.ElementTree as ET
from predecessor_picker import observe, ordinary_transition

PACKAGE = 'com.android.providers.media'
COMPONENT = PACKAGE+'/Picker'


class FakeUx:
    def __init__(self, rows, focus=COMPONENT):
        self.root = ET.Element('root')
        for label, checked, enabled, multi in rows:
            row = ET.SubElement(self.root,'node', package=PACKAGE, clickable='true', enabled='true')
            ET.SubElement(row,'node', package=PACKAGE, checkable='true', enabled=enabled,
                          checked=checked, text=label, attrib={'class':'android.widget.RadioButton'})
            if multi:
                ET.SubElement(row,'node', package=PACKAGE, text='other-label')
        self.focus = focus
    def nodes(self): return list(self.root.iter('node'))
    def ui_dump_status(self): return f"{len(self.nodes())} nodes" 
    def focused_component(self): return self.focus
    def bounds(self,node): return (0,0,10,10)
    def label(self,node): return node.get('text','')


class PickerObservation(unittest.TestCase):
    def observe(self, rows, excluded=(), focus=COMPONENT):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = observe(FakeUx(rows,focus), set(excluded))
        self.assertNotIn('private-tone',out.getvalue())
        return result,out.getvalue()

    def test_existing_selector_visible_distinct_and_excluded(self):
        rows = [('Default','true','true',False),('private-tone-a','false','true',False),
                ('private-tone-b','false','true',False)]
        result, log = self.observe(rows, ['private-tone-a'])
        self.assertEqual(result[1][0], 'private-tone-b')
        self.assertIn("'excluded_previous': 1",log)
        result,_ = self.observe(rows[1:])
        self.assertIsNone(result[1])

    def test_verified_viewport_requires_radio_containment_and_system_identity(self):
        ux = FakeUx([('Default','true','true',False),('private-tone-a','false','true',False)])
        rows = list(ux.root)
        for row in rows: ux.root.remove(row)
        view = ET.SubElement(ux.root,'node',package=PACKAGE,scrollable='true',enabled='true',
                             attrib={'class':'android.widget.ListView','resource-id':'android:id/list'})
        view.extend(rows)
        with contextlib.redirect_stdout(io.StringIO()):
            result = observe(ux, set())
        self.assertEqual(result[3], [('android.widget.ListView','android:id/list',(0,0,10,10))])
        view.set('resource-id','untrusted:id/list')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(observe(ux, set())[3], [])
        view.set('resource-id','android:id/list')
        view.remove(rows[1]); ux.root.append(rows[1])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(observe(ux, set())[3], [])

    def test_diagnostics_reject_ambiguity_disabled_and_unfocused(self):
        result,log = self.observe([('Default','true','true',False),
                    ('private-tone-a','false','false',False),
                    ('private-tone-b','false','true',True)])
        self.assertIsNone(result[1])
        self.assertIn('missing-or-multiple-labels',log)
        result,_ = self.observe([('Default','true','true',False),('private-tone-a','false','true',False),
                                ('private-tone-a','false','true',False)])
        self.assertIsNone(result[1])
        result,_ = self.observe([],focus='com.example.unrelated/Activity')
        self.assertIsNone(result)


def pref(cat,sound,imp,lock):
    return sound,imp,'false',f"NotificationChannel{{mId='{cat}', mSound={sound}, mImportance={imp}, mBypassDnd=false, mDeleted=false, mUserLockedFields={lock}}}"


class Transition(unittest.TestCase):
    def test_target_only_distinct_concrete_tone_lock(self):
        target, peer = 'ntf-message-4','ntf-message-3'
        ordinary = 'content://settings/system/notification_sound'
        tone = 'content://media/internal/audio/media/9'
        before = {target:pref(target,ordinary,4,'0'),peer:pref(peer,ordinary,3,'0')}
        after = {**before,target:pref(target,tone,4,'20')}
        self.assertTrue(ordinary_transition(before,after,target,4))
        self.assertFalse(ordinary_transition(before,{**after,peer:pref(peer,tone,3,'20')},target,4))
        self.assertFalse(ordinary_transition(before,{**after,target:pref(target,tone,3,'20')},target,4))
        self.assertFalse(ordinary_transition(before,{**after,target:pref(target,ordinary,4,'20')},target,4))
        self.assertFalse(ordinary_transition(before,{**after,target:pref(target,tone,4,'0')},target,4))


if __name__ == '__main__':
    unittest.main()
