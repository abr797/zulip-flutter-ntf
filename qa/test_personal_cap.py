"""Caller-model checks; no device/physical PASS is established here."""
import hashlib
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from personal_sound_cap import CAP_SUITE, CHANNELS_BY_ACCOUNT, REFUSED, LIMIT_MESSAGE, cap_case
from personal_sound_routing import APP, SETTINGS, LOCAL_EFFECT_COUNTERS, personal_case_checks
from test_personal_sound_evidence import pref, DEFAULT

OWNERS={101:'a'*64,102:'b'*64}
BASE={'ntf-message-2':pref('ntf-message-2','null',importance=2)}


def poll(read, description, seconds=45):
    result=read()
    if not result: raise RuntimeError(description)
    return result


class CapModel:
    def __init__(self, defect=None):
        self.defect=defect
        self.prefs=BASE.copy()
        self.rules={}
        self.page='rules'
        self.uid=None
        self.adds=[]
        self.deliveries=[]
        self.refusal=False
        self.at_top=False
        self.swipes=0

    def preferences(self): return self.prefs.copy()
    def control(self,path):
        if path!='/stats':raise RuntimeError('Unexpected endpoint')
        return {k:int(self.refusal and self.defect=='side-effect' and k=='posts') for k in LOCAL_EFFECT_COUNTERS}
    def adb(self,*args):
        if args[:3]==('shell','cmd','notification'):
            return 'new-key' if self.refusal and self.defect=='new-key' else ''
        if args[:3]==('shell','input','swipe'):
            self.swipes+=1;self.at_top=True;return ''
        raise RuntimeError('Unexpected Android action')
    def nodes(self):
        nodes=[{'package':APP,'scrollable':'true','bounds':'[0,0][100,100]'}]
        if self.at_top:nodes.append({'package':APP,'text':'System restrictions and blocks on the original priority still apply.','bounds':'[0,0][100,20]'})
        return nodes
    def bounds(self,n): return [0,0,100,100]
    def label(self,n): return n.get('text','')
    def granted(self): return True
    def zen(self): return '0'
    def focused_component(self): return (SETTINGS if self.page=='settings' else APP)+'/Screen'
    def candidates(self,text,*,package=APP,clickable=False):
        if self.page=='rules' and package==APP and text in ('Individual sounds','Add'):
            return [{'text':text,'enabled':'true'}]
        if self.page=='rules' and package==APP and text==LIMIT_MESSAGE and self.refusal and self.at_top and self.defect!='false-status':
            return [{'text':text}]* (2 if self.defect=='double-status' else 1)
        if self.page=='settings' and package==SETTINGS and text=='Individual sound '+self.last[-12:]:
            return [{'text':text,'enabled':'true'}]
        return []
    def node(self,text,**kwargs):
        if (self.page=='rules' and text=='No individual rules configured') or (self.page=='picker' and text=='Choose channel'):
            return True
        raise RuntimeError('Unexpected node')
    def contains(self,text,**kwargs):
        if self.page=='confirm' and text.startswith('Create a separate Android category'): return True
        if self.page=='rules' and text==LIMIT_MESSAGE and self.refusal and self.defect!='false-status':return True
        if self.page=='rules' and text=='Category available · '+self.last[-12:]: return True
        raise RuntimeError('Unexpected or missing status')
    def click(self,text,**kwargs):
        if text==REFUSED[1] and self.page=='picker': self.page='confirm'
        elif text=='Configure in Android' and self.page=='confirm':
            self.refusal=True
            self.page='settings' if self.defect in ('opened-settings','per-account-20') else 'rules'
            if self.defect=='extra-category': self.prefs['extra']=pref('extra',DEFAULT)
            if self.defect=='evicted-rule': self.rules.pop(next(iter(self.rules)))
        else: raise RuntimeError('Unexpected click')
    def tap(self,node):
        if self.page!='rules' or node['text']!='Add':raise RuntimeError('Unexpected tap')
        self.page='picker'
    def back(self):
        if self.page!='settings': raise RuntimeError('Unexpected back')
        self.page='rules'
    def open(self,ux,wait_until,*,uid=102): self.uid=uid;self.page='rules'
    def add(self,ux,wait_until,owner,channel,name,**kwargs):
        if owner!=OWNERS[self.uid] or len(self.rules)>=20:raise RuntimeError('Wrong cap creation')
        if self.defect=='per-account-10' and sum(o==owner for o,_ in self.rules)>=10:
            raise RuntimeError('Incorrect per-account cap refused eleventh rule')
        category='ntf-message-personal-'+owner+'-'+hashlib.sha256(f'{owner}:{channel}'.encode()).hexdigest()
        self.prefs[category]=pref(category,DEFAULT)
        self.rules[(owner,channel)]=category
        self.last=category
        self.adds.append((self.uid,channel,name))
        self.page='settings'
        return category,self.prefs.copy()
    def deliver(self,uid,case,rules):
        from personal_sound_fixture import CASES
        channel=CASES[case][1]
        if rules.get((OWNERS[uid],channel))!=self.rules.get((OWNERS[uid],channel)):
            raise RuntimeError('Wrong actual retained/fallback route')
        self.deliveries.append((uid,channel))
        if self.defect=='delivery-mutation':self.prefs.pop(next(iter(self.rules.values())))


class CapTests(unittest.TestCase):
    def scenario(self,ux):
        with redirect_stdout(StringIO()), patch('personal_sound_cap.start_personal_case',return_value=(OWNERS,ux.deliver,BASE)), \
             patch('personal_sound_cap.open_rules',side_effect=ux.open),patch('personal_sound_cap.exit_home'), \
             patch('personal_sound_cap.add_rule',side_effect=ux.add):
            cap_case(ux,poll)

    def test_global_20_then_refuse_21_and_deliver_all_retained_rules(self):
        ux=CapModel(); self.scenario(ux)
        expected=[(uid,ch) for uid in (101,102) for ch,_,_ in CHANNELS_BY_ACCOUNT[uid]]
        self.assertEqual([(uid,ch) for uid,ch,_ in ux.adds],expected)
        self.assertEqual(ux.deliveries,expected+[(102,REFUSED[0]),(102,44),(101,44)])
        self.assertEqual(len(ux.rules),20)
        self.assertTrue(ux.refusal)
        self.assertEqual(ux.swipes,1)

    def test_reject_false_status_extra_category_eviction_wrong_focus_or_delivery_mutation(self):
        for defect in ('false-status','extra-category','evicted-rule','opened-settings','delivery-mutation','double-status','side-effect','new-key','per-account-10','per-account-20'):
            with self.subTest(defect=defect),self.assertRaises(RuntimeError): self.scenario(CapModel(defect))

    def test_dispatch_is_real_and_manifest_registration_explicit(self):
        from sequential_qa import acceptance_registry
        self.assertIn(CAP_SUITE,acceptance_registry())
        with patch('personal_sound_cap.cap_case') as handler:
            personal_case_checks(object(),poll,object())[CAP_SUITE]()
            self.assertEqual(handler.call_count,1)
