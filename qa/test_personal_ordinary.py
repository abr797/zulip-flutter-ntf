"""Model tests for exact ordinary UI evidence (not Android executions)."""
import unittest
from unittest.mock import Mock, patch
from contextlib import redirect_stdout
import io
from xml.etree import ElementTree as ET
from personal_sound_ordinary import locale_tags, category_title, ordinary_labels, ordinary_case, ordinary_row, ordinary_ids
from test_personal_sound_evidence import APP

class OrdinaryEvidenceTest(unittest.TestCase):
    def test_exact_locale_readback(self):
        for tags in ('','ru-RU','en-US'):
            self.assertEqual(locale_tags(f'Locales for {APP} for user 0 are [{tags}]'),tags)
        for bad in ('',f'Locales for {APP} for user 10 are [ru-RU]',
                    'Locales for other for user 0 are [ru-RU]',f'Locales for {APP} for user 0 are [en-US]\nextra'):
            with self.assertRaises(RuntimeError): locale_tags(bad)
    def test_all_five_descriptions_and_system_ids(self):
        for lang in ('en','ru'):
            title,note,rows=ordinary_labels(lang)
            self.assertEqual(len(rows),5)
            self.assertIn('ntfy4zulip',note)
            self.assertTrue(all(desc.startswith(str(i)+' — ') for i,(_,desc) in enumerate(rows,1)))
        self.assertIn('default priority',category_title(3))
        self.assertIn('maximum priority',category_title(5))
        with self.assertRaises(ValueError): category_title(0)

    def test_row_binding_rejects_swapped_missing_duplicate_and_aggregate(self):
        for lang in ('en','ru'):
            _,_,rows=ordinary_labels(lang)
            title,desc=rows[0]; peer,peer_desc=rows[1]
            def row(t,d,clickable='true'):
                n=ET.Element('node',package=APP,clickable=clickable,enabled='true',label=t)
                ET.SubElement(n,'node',package=APP,label=d)
                return n
            good=row(title,desc)
            for nodes,expected in (([good],good),([row(title,peer_desc),row(peer,desc)],None),
                                   ([row(title,'')],None),([good,row(title,desc)],None),
                                   ([row(title,desc,'false')],None)):
                ux=Mock()
                ux.nodes.return_value=[n for root in nodes for n in root.iter('node')]
                ux.bounds.return_value=(0,0,100,100)
                ux.label.side_effect=lambda n:n.get('label','')
                self.assertIs(ordinary_row(ux,title,desc),expected)
            aggregate=row(title,desc); aggregate.append(row(peer,peer_desc,'false'))
            ux.nodes.return_value=list(aggregate.iter('node'))
            self.assertIsNone(ordinary_row(ux,title,desc))

    def test_category_ids_require_exact_live_names(self):
        prefs={f'ntf-message-{i}':('null',i,'false',f'mName={category_title(i)}, mDeleted=false') for i in range(1,6)}
        ordinary_ids(prefs)
        for bad in ({k:v for k,v in prefs.items() if k!='ntf-message-1'},
                    {**prefs,'ntf-message-9':prefs['ntf-message-1']},
                    {**prefs,'ntf-message-1':prefs['ntf-message-2']},
                    {**prefs,'ntf-message-1':('null',1,'false',f'mName={category_title(1)}, mDeleted=true')}):
            with self.assertRaises(RuntimeError): ordinary_ids(bad)

    def test_caller_requires_five_native_targets_and_restores_locale(self):
        for lang in ('en','ru'):
            for failure in (False,True):
                with self.subTest(lang=lang,failure=failure),redirect_stdout(io.StringIO()):
                    ux=Mock()
                    locale=['']
                    def adb(*a):
                        if a[:3]==('shell','cmd','locale'):
                            if a[3]=='get-app-locales':
                                return f'Locales for {APP} for user 0 are [{locale[0]}]'
                            if a[3]=='set-app-locales':
                                locale[0]=a[-1] if '--locales' in a else ''
                                return ''
                        return ''
                    ux.adb.side_effect=adb
                    ux.select_default_silence.return_value={'ntf-message-3':'silence'}
                    ux.candidates.return_value=[True]
                    ux.category_switch.side_effect=[None,RuntimeError('wrong OS target')] if failure else None
                    deliver=Mock()
                    with patch('personal_sound_ordinary.start_personal_case',return_value=({},deliver,{'ntf-message-3':'before'})), \
                         patch('personal_sound_ordinary.guard_state'),patch('personal_sound_ordinary.ordinary_ids'),patch('personal_sound_ordinary.ordinary_row',return_value=True),patch('personal_sound_ordinary._scroll_action'),patch('personal_sound_ordinary._focus',return_value=True):
                        def poll(read,label): return read()
                        if failure:
                            with self.assertRaises(RuntimeError): ordinary_case(ux,poll,lang)
                            self.assertEqual(deliver.call_count,0)
                        else:
                            ordinary_case(ux,poll,lang)
                            self.assertEqual([x.args[0] for x in ux.category_switch.call_args_list],[category_title(i) for i in range(1,6)])
                            self.assertEqual(deliver.call_count,5)
                        self.assertEqual(locale[0],'')

if __name__=='__main__': unittest.main()
