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


# Synthetic replay of #10's measured class/count/clickability distribution;
# labels, exact row geometry and XML nesting were not captured on device.
SYSTEM_PICKER = 'com.android.soundpicker'
SYSTEM_COMPONENT = SYSTEM_PICKER+'/com.android.soundpicker.RingtonePickerActivity'


class ObservedShapeUx(FakeUx):
    def __init__(self):
        self.root = ET.Element('root')
        self.focus = SYSTEM_COMPONENT
        self.view = ET.SubElement(self.root, 'node', package=SYSTEM_PICKER,
            scrollable='true', enabled='true', bounds='162,244,918,1604',
            attrib={'class':'android.widget.ListView','resource-id':'android:id/select_dialog_listview'})
        self.rows = []
        for i, label in enumerate(['Default','None'] + [f'private-tone-{i}' for i in range(9)]):
            row = ET.SubElement(self.view, 'node', package=SYSTEM_PICKER,
                enabled='true', checkable='true', checked='true' if i == 0 else 'false',
                clickable='true' if i < 2 else 'false', text=label,
                bounds=f'162,{250+120*i},918,{350+120*i}',
                attrib={'class':'android.widget.CheckedTextView'})
            self.rows.append(row)
        self.ok = ET.SubElement(self.root,'node',package=SYSTEM_PICKER,text='OK',
              enabled='true',clickable='true',bounds='700,1700,900,1800')
    def bounds(self,node):
        value = node.get('bounds')
        if not value: return None
        a,b,c,d = map(int,value.split(','))
        return (a,b,c,d) if 0<=a<c<=1080 and 0<=b<d<=1920 else None


class DirectRowObservation(unittest.TestCase):
    def state(self,ux,excluded=()):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            result = observe(ux,set(excluded))
        self.assertNotIn('private-tone',out.getvalue())
        return result,out.getvalue()

    def test_observed_nonclickable_tone_rows_are_selectable(self):
        ux = ObservedShapeUx()
        result,log = self.state(ux)
        self.assertIsNotNone(result[1])
        self.assertEqual(result[1][0], 'private-tone-0')
        self.assertIs(result[1][2], ux.rows[2])
        self.assertIsNone(result[5])
        self.assertTrue(result[6])
        self.assertIn("'no-clickable-ancestor': 9",log)
        result,_ = self.state(ux, ['private-tone-0'])
        self.assertEqual(result[1][0], 'private-tone-1')


    def test_direct_rows_fail_closed_on_wrong_list_or_geometry(self):
        for mutation in ('wrong-id','outside','overlap','outside-list','offscreen','wrong-class','disabled',
                         'unknown-checked','double-checked','none-checked','missing-confirm',
                         'duplicate-confirm','foreign-focus','other-picker-activity','scrollable-row',
                         'conflicting-label','nested-action'):
            ux = ObservedShapeUx()
            if mutation == 'wrong-id':
                ux.view.set('resource-id','android:id/other')
            elif mutation == 'outside':
                ux.view.remove(ux.rows[2]); ux.root.append(ux.rows[2])
            elif mutation == 'overlap':
                ux.rows[2].set('bounds',ux.rows[1].get('bounds'))
            elif mutation == 'outside-list':
                ux.rows[2].set('bounds','162,10,918,100')
            elif mutation == 'offscreen':
                ux.rows[2].set('bounds','162,1921,918,2021')
            elif mutation == 'wrong-class':
                ux.rows[2].set('class','android.widget.RadioButton')
            elif mutation == 'disabled':
                ux.rows[2].set('enabled','false')
            elif mutation == 'unknown-checked':
                ux.rows[2].set('checked','unknown')
            elif mutation == 'double-checked':
                ux.rows[2].set('checked','true')
            elif mutation == 'none-checked':
                ux.rows[0].set('checked','false')
            elif mutation == 'missing-confirm':
                ux.root.remove(ux.ok)
            elif mutation == 'duplicate-confirm':
                ux.root.append(ET.fromstring(ET.tostring(ux.ok)))
            elif mutation == 'foreign-focus':
                ux.focus = 'com.example.unrelated/Activity'
            elif mutation == 'other-picker-activity':
                ux.focus = SYSTEM_PICKER+'/OtherActivity'
            elif mutation == 'scrollable-row':
                ux.rows[2].set('scrollable','true')
            elif mutation == 'conflicting-label':
                ET.SubElement(ux.rows[2],'node',package=SYSTEM_PICKER,text='other')
            elif mutation == 'nested-action':
                ET.SubElement(ux.rows[2],'node',package=SYSTEM_PICKER,clickable='true')
            with self.subTest(mutation=mutation):
                result,_ = self.state(ux)
                self.assertTrue(result is None or result[1] is None)

    def test_direct_rows_preserve_unique_labels_and_exclusion(self):
        ux = ObservedShapeUx()
        ux.rows[3].set('text',ux.rows[2].get('text'))
        result,_ = self.state(ux)
        self.assertEqual(result[1][0], 'private-tone-2')
        result,_ = self.state(ux, [f'private-tone-{i}' for i in range(9)])
        self.assertIsNone(result[1])
        ux.rows[2].set('text','Default')
        result,_ = self.state(ux)
        self.assertIsNone(result[1])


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
        self.assertFalse(ordinary_transition(before,{**after,target:pref(target,'null',4,'20')},target,4))
        self.assertFalse(ordinary_transition(after,after,target,4))


if __name__ == '__main__':
    unittest.main()
