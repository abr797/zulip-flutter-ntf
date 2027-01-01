"""Model regressions for exact cached recovery and disconnected Zulip paths."""
import unittest
from unittest.mock import Mock, patch
from contextlib import redirect_stdout
import io
from personal_sound_recovery import recovery_case, reconnect, reverse_ports, no_zulip, exact_publication, cold_fallback_case, exact_personal_read, OFFLINE_COUNTERS
from test_personal_sound_evidence import OWNER, A
from test_personal_cases import poll

UIDS=('101','102')
EVENT='QA0000000001'
PEER='QA0000000002'
NEXT='QA0000000003'
def state():
    return dict(active={'101':1,'102':1},subscriptions={'101':3,'102':4},
                last_since_event={'101':PEER,'102':EVENT}, logins={'101':1,'102':1},posts={'101':0,'102':1},
                post_attempts={'101':0,'102':1},publishes={'101':2,'102':4})

class RecoveryTest(unittest.TestCase):
    def test_exact_fresh_subscription_and_per_account_cursor(self):
        before=state()
        after={**before,'subscriptions':{'101':4,'102':5}}
        self.assertTrue(reconnect(before,after,{101:PEER,102:EVENT}))
        for mutation in ({'subscriptions':before['subscriptions']},
                         {'last_since_event':{'101':EVENT,'102':PEER}},
                         {'active':{'101':1,'102':0}}, {'post_attempts':{'101':0,'102':2}},
                         {'logins':{'101':1,'102':2}}):
            self.assertFalse(reconnect(before,{**after,**mutation},{101:PEER,102:EVENT}))

    def test_network_isolation_scope_and_finally(self):
        class Model:
            def __init__(self):self.ports={18765,18766,18768}; self.actions=[]
            def adb(self,*args):
                if args==('reverse','--list'):
                    return '\n'.join(f'host tcp:{p} tcp:{p}' for p in sorted(self.ports))
                if args==('shell','getprop','ro.kernel.qemu'): return '1'
                if args==('shell','getprop','ro.build.version.sdk'): return '33'
                if args[:2]==('reverse','--remove'):
                    self.ports.remove(int(args[2].split(':')[1]));self.actions.append(args);return ''
                if args[0]=='reverse' and len(args)==3:
                    self.ports.add(int(args[1].split(':')[1]));self.actions.append(args);return ''
                raise AssertionError(args)
        for failure in (False,True):
            ux=Model()
            def isolated():
                self.assertEqual(ux.ports,{18766})
                if failure: raise RuntimeError('failed inside')
            if failure:
                with self.assertRaises(RuntimeError):
                    with no_zulip(ux): isolated()
            else:
                with no_zulip(ux): isolated()
            self.assertEqual(ux.ports,{18765,18766,18768})
            self.assertEqual(len(ux.actions),4)
        for bad in ('host tcp:18765 tcp:18766','host tcp:18765 tcp:18765\nhost tcp:18765 tcp:18765','host localabstract:else tcp:18766',''):
            if not bad:self.assertEqual(reverse_ports(bad),set())
            else:
                with self.assertRaises(RuntimeError): reverse_ports(bad)

    def test_legacy_or_control_publication_requires_exact_fresh_event(self):
        for fault in ('none','wrong-anchor','bad-id','old-id','peer','no-publish'):
            ux=Mock()
            ux.adb.return_value='' if fault!='old-id' else f'0|io.github.abr797.pulse|5133382|ntf-message:{OWNER}:{EVENT}|10100'
            before=state(); after={**before,'publishes':{'101':3 if fault=='peer' else 2,'102':4 if fault=='no-publish' else 5}}
            ux.control.side_effect=[before,{'sent':1,'failed':0,'event_id':EVENT if fault!='bad-id' else 'bad','message_id':10202 if fault!='wrong-anchor' else 10203},after]
            if fault=='none':self.assertEqual(exact_publication(ux,102,'/publish',{'kind':2},10202,set()),EVENT)
            else:
                with self.assertRaises(RuntimeError): exact_publication(ux,102,'/publish',{'kind':2},10202,set())

    def test_recovery_waits_for_exact_receipt_before_positive_controls(self):
        for fault in ('none','wrong-cursor','no-receipt'):
            ux=Mock(); ux.adb.return_value='stopped=true'
            ux.control.side_effect=[state(),{**state(),'active':{'101':0,'102':0}},{**state(),'active':{'101':0,'102':0}}]
            order=[]
            def deliver(uid,case,rules):
                order.append(('deliver',uid,case))
                return 'qa-channel',EVENT if uid==102 else PEER
            def pub(ux,uid,case,seen):
                order.append(('queued',uid,case))
                return 'qa-channel',NEXT if uid==102 else 'QA0000000004'
            def wait_state(predicate,label,timeout):
                s=state()
                if 'closed' in label:s['active']={'101':0,'102':0}
                elif 'recover' in label:
                    s['subscriptions']={'101':4,'102':5}
                    if fault=='wrong-cursor':s['last_since_event']['102']=PEER
                else:raise AssertionError(label)
                if not predicate(s):raise RuntimeError(label)
            ux.wait_state.side_effect=wait_state
            def observe(ux,wait_until,event,owner,category,importance,**kwargs):
                order.append(('receipt',event,category))
                if fault=='no-receipt':raise RuntimeError('missing exact record')
                return owner
            with redirect_stdout(io.StringIO()), patch('personal_sound_recovery.start_personal_case',return_value=({101:'b'*64,102:OWNER},deliver,{})), \
                 patch('personal_sound_recovery.single_tone_rule',return_value=(A,{})),patch('personal_sound_recovery.guard_state'), \
                 patch('personal_sound_recovery.publish_personal',side_effect=pub),patch('personal_sound_recovery.observe_route',side_effect=observe), \
                 patch('personal_sound_recovery.absent'),patch('personal_sound_recovery.time.sleep'),patch('personal_sound_recovery.open_rules'):
                if fault=='none':
                    recovery_case(ux,poll)
                    self.assertEqual(order[-2:],[('deliver',102,'first-low'),('deliver',101,'first-low')])
                    self.assertEqual(order[4:6],[('receipt',NEXT,A),('receipt','QA0000000004','ntf-message-2')])
                else:
                    with self.assertRaises(RuntimeError):recovery_case(ux,poll)
                    self.assertEqual(len([x for x in order if x[0]=='deliver']),2)
    def test_exact_fresh_personal_anchor(self):
        read={'serial':5,'user':102,'anchor':10224,'narrow':[{'operator':'channel','operand':42},{'operator':'topic','operand':'qa-sounds'}]}
        self.assertTrue(exact_personal_read({'numeric_reads':[read]},4,10224))
        for bad in ({**read,'serial':4},{**read,'user':101},{**read,'anchor':10221},{**read,'narrow':read['narrow'][:1]},
                    {**read,'narrow':read['narrow']+[{'operator':'channel','operand':43}]}):
            self.assertFalse(exact_personal_read({'numeric_reads':[bad]},4,10224))

    def test_cold_case_checks_all_routes_before_restored_real_tap(self):
        for fault in ('none','without-cursor','wrong-route','network-leak','peer-mutation'):
            ux=Mock()
            ports={18765,18766,18768}
            stats=state()
            stats.update({k:0 for k in OFFLINE_COUNTERS if k not in stats})
            order=[]
            def adb(*args):
                if args==('reverse','--list'):return '\n'.join(f'host tcp:{p} tcp:{p}' for p in sorted(ports))
                if args==('shell','getprop','ro.kernel.qemu'):return '1'
                if args==('shell','getprop','ro.build.version.sdk'):return '33'
                if args[:2]==('reverse','--remove'):ports.remove(int(args[2].split(':')[1]));return ''
                if args[0]=='reverse':ports.add(int(args[1].split(':')[1]));return ''
                if args[:3]==('shell','dumpsys','package'):return 'stopped=true'
                if args[:3]==('shell','cmd','package'):return 'launcher/.Home'
                return ''
            ux.adb.side_effect=adb
            ux.focused_component.return_value='launcher/launcher.Home'
            ux.control.side_effect=lambda *a:{**stats}
            def wait_state(predicate,label,timeout):
                s=state()
                if 'closed' in label:s['active']={'101':0,'102':0}
                elif 'cold' in label:
                    s['subscriptions']={'101':4,'102':5}
                    if fault=='without-cursor':s['last_since_event']['102']=PEER
                else:raise AssertionError(label)
                if not predicate(s):raise RuntimeError(label)
            ux.wait_state.side_effect=wait_state
            def deliver(uid,case,rules):
                order.append(('deliver',uid,case,ports.copy()))
                return 'qa-channel',f'QA{len(order):010d}'
            def pub(ux,uid,path,params,message,seen):
                self.assertEqual(ports,{18766})
                order.append(('publish',path,params))
                return f'QA{len(order):010d}'
            def observe(ux,wait_until,event,owner,category,importance,**kwargs):
                order.append(('receipt',category,importance))
                if fault=='wrong-route':raise RuntimeError('wrong active route')
                if fault=='network-leak':stats['numeric_serial']+=1
                return owner
            def guard(*args):
                if fault=='peer-mutation' and len(order)>2:raise RuntimeError('peer preference changed')
            def tap(event,anchor,marker,body):
                self.assertEqual(ports,{18765,18766,18768})
                self.assertEqual((anchor,marker,body),(10224,'QA personal 102 first-high','QA personal fixture 102 24'))
                order.append(('tap',event))
            with redirect_stdout(io.StringIO()), patch('personal_sound_recovery.start_personal_case',return_value=({101:'b'*64,102:OWNER},deliver,{})), \
                 patch('personal_sound_recovery.single_tone_rule',return_value=(A,{})),patch('personal_sound_recovery.guard_state',side_effect=guard), \
                 patch('personal_sound_recovery.exact_publication',side_effect=pub),patch('personal_sound_recovery.observe_route',side_effect=observe), \
                 patch('personal_sound_recovery.absent'):
                # Initial selected and peer seed must match exact persisted cursors.
                stats['last_since_event']={'101':PEER,'102':EVENT}
                if fault=='none':
                    cold_fallback_case(ux,poll,tap)
                    self.assertEqual([x[1:] for x in order if x[0]=='receipt'], [('ntf-message-4',4)]*5+[('ntf-message-3',3)]*2)
                    self.assertEqual([x[1:3] for x in order if x[0]=='deliver'][-3:],[(101,'first-low'),(102,'fallback-low'),(102,'first-high')])
                    self.assertEqual(order[-1][0],'tap')
                else:
                    with self.assertRaises(RuntimeError):cold_fallback_case(ux,poll,tap)
                    self.assertFalse(any(x[0]=='tap' for x in order))
                self.assertEqual(ports,{18765,18766,18768})

if __name__=='__main__':unittest.main()
