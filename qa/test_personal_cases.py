"""Public case caller-model checks; actual device execution remains separate."""
from unittest.mock import patch
from contextlib import redirect_stdout
import io
import unittest
from personal_sound_routing import (APP, SETTINGS, add_rule, fallback_case,
    lifecycle_case, local_test_case, return_rule, personal_case_checks, personal_fixture_matches, PERSONAL_SUITES, FALLBACK_SUITE,
    LIFECYCLE_SUITE, DND_SUITE, LOCAL_TEST_SUITE)
from test_personal_sound_evidence import OWNER, A, B, pref, TONE, DEFAULT

PEER = 'b'*64
SAVED = {A:pref(A,TONE,lock='20'), B:pref(B,DEFAULT)}

def poll(read, description, seconds=45):
    value=read()
    if not value:
        raise RuntimeError(description)
    return value


class LifecycleModel:
    """Only admits the reviewed real-screen actions and independent state reads."""
    def __init__(self, mutation=None):
        self.prefs=SAVED.copy()
        self.page='rules'
        self.enabled=True
        self.mutation=mutation
        self.sent=[]
        self.actions=[]
        self.restarted=False

    def preferences(self): return self.prefs.copy()
    def granted(self): return True
    def zen(self): return '0'
    def focused_component(self):
        return (SETTINGS if self.page=='settings' else APP)+'/Screen'
    def candidates(self,text,*,package=APP,clickable=False):
        allowed={'rules':('Individual sounds','Use ordinary sound','Add'),
                 'settings':('Individual sound '+A[-12:],)}
        if self.page=='settings' and self.mutation=='wrong-category': return []
        return [{'action':text,'enabled':'true'}] if text in allowed.get(self.page,()) else []
    def tap(self,node): self.click(node['action'])
    def node(self,text,**kwargs):
        if text=='No individual rules configured' and self.page=='rules' and not self.enabled: return True
        if text=='Choose channel' and self.page=='picker': return True
        raise RuntimeError('Unexpected node')
    def contains(self,text,**kwargs):
        if text.startswith('Category available') and self.enabled and self.page=='rules': return True
        if text.startswith('Its Android') and self.page=='removal': return True
        if text.startswith('Create a separate') and self.page=='confirm': return True
        raise RuntimeError('Unexpected label')
    def click(self,text,**kwargs):
        self.actions.append(text)
        if text=='Use ordinary sound' and self.page=='rules' and self.enabled: self.page='removal'
        elif text=='Cancel' and self.page=='removal':
            self.page='rules'
            if self.mutation=='cancel-peer': self.prefs.pop(B)
        elif text=='Remove rule' and self.page=='removal': self.enabled=False; self.page='rules'
        elif text=='Add' and self.page=='rules' and not self.enabled: self.page='picker'
        elif text=='qa-channel' and self.page=='picker': self.page='confirm'
        elif text=='Configure in Android' and self.page=='confirm': self.enabled=True; self.page='settings'
        else: raise RuntimeError('Unexpected action')
    def back(self):
        if self.page!='settings': raise RuntimeError('Unexpected back')
        self.page='rules'
    def control(self,path):
        if path!='/stats': raise RuntimeError('Unexpected control')
        return {'subscriptions':{'101':2,'102':2},'logins':{'101':1,'102':1},
                'post_attempts':{'101':0,'102':1}}
    def restart(self):
        self.restarted=True
        if self.mutation=='restart-peer': self.prefs.pop(B)
    def wait_state(self,predicate,label):
        stats=self.control('/stats')
        if self.mutation!='stale-stream':
            stats['subscriptions']={'101':3,'102':3}
        stats['active']={'101':1,'102':1}
        if not predicate(stats): raise RuntimeError(label)
    def deliver(self,uid,case,rules):
        self.sent.append((uid,case,dict(rules)))
        # Check expected route at each independent public publish seam.
        expected=A if uid==102 and self.enabled else None
        if rules.get((OWNER if uid==102 else PEER,42))!=expected:
            raise RuntimeError('Incorrect expected route')
        if self.mutation=='delivery-peer' and len(self.sent)==1: self.prefs.pop(B)
        if self.mutation=='stale-owner' and self.restarted: raise RuntimeError('Wrong native lifetime')


class PersonalCaseTests(unittest.TestCase):
    def run_lifecycle(self,ux):
        with redirect_stdout(io.StringIO()), patch('personal_sound_routing.start_personal_case',
                   return_value=({101:PEER,102:OWNER},ux.deliver,{})), \
             patch('personal_sound_routing.single_tone_rule',return_value=(A,SAVED.copy())), \
             patch('personal_sound_routing.open_rules'):
            lifecycle_case(ux,poll)

    def test_lifecycle_expected_fresh_routes_and_user_actions(self):
        ux=LifecycleModel()
        self.run_lifecycle(ux)
        self.assertEqual(ux.actions,['Use ordinary sound','Cancel','Use ordinary sound',
                                    'Remove rule','Add','qa-channel','Configure in Android'])
        self.assertEqual([bool(x[2]) for x in ux.sent],[True,True,False,True,True,True])
        self.assertEqual(ux.sent[-1][0],101)
        self.assertTrue(ux.restarted)
        self.assertEqual(ux.preferences(),SAVED)

    def test_lifecycle_rejects_mutation_wrong_category_and_stale_restart(self):
        for mutation in ('cancel-peer','delivery-peer','wrong-category','restart-peer','stale-stream','stale-owner'):
            with self.subTest(mutation=mutation):
                with self.assertRaises(RuntimeError): self.run_lifecycle(LifecycleModel(mutation))

    def test_fallback_is_independent_and_rejects_changed_preference(self):
        for mutation in (False,True):
            ux=LifecycleModel()
            ux.enabled=False
            with patch('personal_sound_routing.start_personal_case',
                       return_value=({101:PEER,102:OWNER},ux.deliver,{} if mutation else SAVED)), \
                 patch('personal_sound_routing.open_rules'):
                if mutation:
                    with self.assertRaises(RuntimeError): fallback_case(ux,poll)
                else:
                    with redirect_stdout(io.StringIO()): fallback_case(ux,poll)
            self.assertEqual(ux.actions,[])
    def test_local_test_independent_of_picker(self):
        ux=LifecycleModel()
        with patch('personal_sound_routing.start_personal_case',return_value=({101:PEER,102:OWNER},ux.deliver,{})), \
             patch('personal_sound_routing.open_rules'), patch('personal_sound_routing.add_rule',return_value=(A,SAVED)), \
             patch('personal_sound_routing.return_rule'), patch('personal_sound_routing.selected_local_test') as local, \
             patch('personal_sound_routing.select_tone',side_effect=AssertionError('unexpected picker')):
            ux.enabled=False
            local_test_case(ux,poll)
            local.assert_called_once_with(ux,poll,OWNER,A,SAVED)

    def test_add_rule_returns_validated_snapshot_not_later_peer_mutation(self):
        category='ntf-message-personal-'+OWNER+'-ba7b37304e3cb9f89a69f30ebdb57fcaff24f01516546bfb59c6f7bb63c1dbf1'
        old={'ntf-message-2':pref('ntf-message-2','null',importance=2)}
        good={**old,category:pref(category,DEFAULT)}
        class AddModel(LifecycleModel):
            def __init__(self):
                super().__init__()
                self.enabled=False
                self.reads=0
            def preferences(self):
                self.reads+=1
                return (old if self.reads<=2 else good if self.reads==3 else
                        {**good,'ntf-message-2':pref('ntf-message-2',DEFAULT)}).copy()
            def contains(self,text,**kwargs):
                if text.startswith('Category available') and self.page=='rules': return True
                return super().contains(text,**kwargs)
        ux=AddModel()
        self.assertEqual(add_rule(ux,poll,OWNER,42,'qa-channel'),(category,good))
        # Later mutated peer cannot become the accepted baseline.
        with self.assertRaises(RuntimeError): return_rule(ux,poll,category,good)

    def test_registry_includes_each_independent_case(self):
        from sequential_qa import acceptance_registry, fixture_name_for
        self.assertTrue({FALLBACK_SUITE,LIFECYCLE_SUITE,DND_SUITE,LOCAL_TEST_SUITE}<=set(PERSONAL_SUITES))
        self.assertTrue(set(PERSONAL_SUITES)<=set(acceptance_registry()))
        ux=object(); observe=object()
        checks=personal_case_checks(ux,poll,observe)
        self.assertEqual(set(checks),set(PERSONAL_SUITES))
        for suite,func in zip(PERSONAL_SUITES[:5],('routing_case','fallback_case','lifecycle_case','dnd_case','local_test_case'),strict=True):
            with self.subTest(suite=suite),patch('personal_sound_routing.'+func) as handler:
                checks[suite]()
                handler.assert_called_once_with(ux,poll,*([observe] if func=='routing_case' else []))
        from personal_sound_routing import ORIGINAL_BLOCK_SUITE, PERSONAL_BLOCK_SUITE, PERMISSION_SUITE, ORDINARY_EN_SUITE, ORDINARY_RU_SUITE
        # The dispatch table imports these modules when it is built.
        with patch('personal_sound_blocks.category_block_case') as block, \
             patch('personal_sound_blocks.permission_block_case') as permission, \
             patch('personal_sound_ordinary.ordinary_case') as ordinary:
            checks=personal_case_checks(ux,poll,observe)
            checks[ORIGINAL_BLOCK_SUITE](); block.assert_called_once_with(ux,poll,original=True)
            block.reset_mock()
            checks[PERSONAL_BLOCK_SUITE](); block.assert_called_once_with(ux,poll,original=False)
            checks[PERMISSION_SUITE](); permission.assert_called_once_with(ux,poll)
            checks[ORDINARY_EN_SUITE](); ordinary.assert_called_once_with(ux,poll,'en')
            ordinary.reset_mock()
            checks[ORDINARY_RU_SUITE](); ordinary.assert_called_once_with(ux,poll,'ru')
        from personal_sound_routing import RECOVERY_SUITE, COLD_FALLBACK_SUITE, LIFETIME_SUITE
        with patch('personal_sound_recovery.recovery_case') as recovery, patch('personal_sound_recovery.cold_fallback_case') as cold, patch('personal_sound_lifetime.lifetime_case') as lifetime:
            tap=object(); logout=object()
            checks=personal_case_checks(ux,poll,observe,tap_selected=tap,logout=logout)
            checks[RECOVERY_SUITE](); recovery.assert_called_once_with(ux,poll)
            checks[COLD_FALLBACK_SUITE](); cold.assert_called_once_with(ux,poll,tap)
            checks[LIFETIME_SUITE](); lifetime.assert_called_once_with(ux,poll,logout)
        for suite in PERSONAL_SUITES:
            self.assertEqual(fixture_name_for(suite),'managed-personal-fixture.json')
            self.assertTrue(personal_fixture_matches([{'personal_sounds':True}]*2,suite))
            self.assertFalse(personal_fixture_matches([{},{}],suite))
            self.assertFalse(personal_fixture_matches([{}, {'personal_sounds':True}],suite))
        self.assertEqual(fixture_name_for('positive-channel'),'managed-fixture.json')
        self.assertTrue(personal_fixture_matches([{},{}],'positive-channel'))
        self.assertFalse(personal_fixture_matches([{'personal_sounds':True}]*2,'positive-channel'))

if __name__=='__main__': unittest.main()
