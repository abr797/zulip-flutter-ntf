"""One real missing-category fault on disposable API33, never a rule/ tone write.

The separate instrumentation runs as the target UID via documented userdebug
root instrumentation, invokes only public NotificationManager APIs and never
uses the permanent signing key. Host acceptance requires exact native readback.
"""
import hashlib
import re

from personal_sound_routing import (APP, SETTINGS, _focus, _scroll_action, add_rule,
    local_effects_unchanged, open_rules, publish_personal, return_rule, select_tone,
    selected_local_test, start_personal_case)
from personal_sound_blocks import absent, blocked_local_test, guard_state, received_without_display
from personal_sound_lifetime import exit_home
from personal_sound_recovery import force_stopped, reconnect, reopen

PROBE_PACKAGE=APP+'.qa.missing'
RUNNER=PROBE_PACKAGE+'/.CategoryFault'
PROBE_CATEGORY='ntf-qa-missing-category-probe'
PEER_CATEGORY='ntf-qa-missing-category-peer'


def deleted_only(before,after,category):
    """No other row changes; the API33 tombstone differs only in deletion fields."""
    if category not in before or set(after)-set(before) or set(before)-set(after)-{category}:
        return False
    if any(after[k]!=v for k,v in before.items() if k!=category):
        return False
    old=before[category]
    def fields(row,deleted):
        if (row[1:3]!=(3,'false') or not row[3].startswith("NotificationChannel{mId='"+category+"',")
                or re.findall(r'\bmId=([^,}]*)',row[3])!=["'"+category+"'"]
                or re.findall(r'\bmDeleted=([^,}]*)',row[3])!=[deleted]
                or re.findall(r'\bmSound=([^,}]*)',row[3])!=[row[0]]
                or re.findall(r'\bmImportance=([^,}]*)',row[3])!=['3']
                or re.findall(r'\bmBypassDnd=([^,}]*)',row[3])!=['false']):
            return False
        times=re.findall(r'\bmDeletedTimeMs=([^,}]*)',row[3])
        return len(times)==1 and re.fullmatch(r'-?\d+',times[0]) is not None and (int(times[0])>0 if deleted=='true' else times[0]=='-1')
    if not fields(old,'false'):return False
    if category not in after:return True
    new=after[category]
    stable=lambda row:re.sub(r'\bm(?:Deleted|DeletedTimeMs)=[^,}]+','',row[3])
    return fields(new,'true') and old[:3]==new[:3] and stable(old)==stable(new)


def fault_args(owner,category):
    if not isinstance(owner,str) or not re.fullmatch(r'[0-9a-f]{64}',owner):raise ValueError('Invalid exact lifetime')
    expected=f'ntf-message-personal-{owner}-'+hashlib.sha256(f'{owner}:42'.encode('ascii')).hexdigest()
    if category!=expected:raise ValueError('Unexpected category target')
    return ['-e','mode','personal','-e','owner',owner,'-e','category',category]


def fault_result(output,mode,uid):
    # No generic OK/exit code or partial/duplicate/unknown output counts.
    lines=output.strip().splitlines()
    return sorted(lines)==sorted([f'INSTRUMENTATION_RESULT: qa_fault={mode}',
        f'INSTRUMENTATION_RESULT: qa_uid={uid}','INSTRUMENTATION_CODE: -1'])


def require_fault_environment(adb):
    props={'ro.kernel.qemu':'1','ro.build.version.sdk':'33','ro.product.cpu.abi':'x86_64','ro.debuggable':'1'}
    if any(adb('shell','getprop',k).strip()!=v for k,v in props.items()) or adb('shell','id','-u').strip()!='0':
        raise RuntimeError('Fault helper requires disposable rooted API33 x86_64')
    if adb('shell','getprop','ro.build.type').strip() not in ('userdebug','eng'):
        raise RuntimeError('Unexpected Android build type')
    entries=adb('shell','pm','list','instrumentation').splitlines()
    targets=[x.strip() for x in entries if x.startswith('instrumentation:'+PROBE_PACKAGE+'/')]
    if targets not in ([f'instrumentation:{RUNNER} (target={APP})'],
                       [f'instrumentation:{PROBE_PACKAGE}/{PROBE_PACKAGE}.CategoryFault (target={APP})']):
        raise RuntimeError('Exact independent native fault instrumentation not installed')
    uid_rows=adb('shell','pm','list','packages','-U','--user','0',APP).splitlines()
    matches=[re.fullmatch(r'package:'+re.escape(APP)+r' uid:([1-9][0-9]+)',x.strip()) for x in uid_rows]
    ids=[int(m[1]) for m in matches if m]
    if len(ids)!=1 or not 10000<=ids[0]<100000:
        raise RuntimeError('Unique target app UID on user 0 not observed')
    return ids[0]


def run_fault(adb,mode,*,owner=None,category=None):
    if mode=='personal':
        args=fault_args(owner,category)
    elif mode in ('seed-probe','delete-probe') and owner is None and category is None:
        args=['-e','mode',mode]
    else:raise ValueError('Unapproved native fault mode')
    uid=require_fault_environment(adb)
    output=adb('shell','am','instrument','-w','-r','--user','0',*args,RUNNER)
    if not fault_result(output,mode,uid):raise RuntimeError('Exact native fault receipt not observed')
    print('Actual native fault receipt: '+mode+' from exact application UID',flush=True)


def missing_case(ux,wait_until):
    owners,deliver,_=start_personal_case(ux,wait_until)
    rules={}
    chosen=set()
    for uid in (101,102):
        if uid==102:exit_home(ux,wait_until)
        open_rules(ux,wait_until,uid=uid)
        ux.node('No individual rules configured')
        cat,prefs=add_rule(ux,wait_until,owners[uid],42,'qa-channel')
        prefs,label=select_tone(ux,cat,prefs,chosen,wait_until)
        chosen.add(label)
        rules[(owners[uid],42)]=cat
        return_rule(ux,wait_until,cat,prefs)
    target=rules[(owners[102],42)]
    cursors={}
    for uid in (101,102):
        _,cursors[uid]=deliver(uid,'first-low',rules)
        guard_state(ux,prefs)
    before=ux.control('/stats')
    force_stopped(ux)
    guard_state(ux,prefs)
    # The helper only deletes this OS category. Restart from the same
    # installed APK and real app rule/receiver state afterwards.
    run_fault(ux.adb,'personal',owner=owners[102],category=target)
    force_stopped(ux)
    stopped=ux.control('/stats')
    if not local_effects_unchanged(before,stopped) or any(stopped[k]!=before[k] for k in ('logins','registers')):
        raise RuntimeError('Native fault changed synthetic account/message effects')
    after=ux.preferences()
    if not deleted_only(prefs,after,target):
        raise RuntimeError('Exact target-only OS deletion not observed')
    guard_state(ux,after)
    absent(ux,cursors[102],owners[102])
    reopen(ux)
    ux.wait_state(lambda s:reconnect(stopped,s,cursors),'both fresh receivers with exact saved cursors',120)
    guard=lambda:guard_state(ux,after)
    guard()
    open_rules(ux,wait_until)
    ux.node('Category needs setup · '+target[-12:])
    keys=set(ux.adb('shell','cmd','notification','list').splitlines())
    blocked_local_test(ux,wait_until,owners[102],'Could not submit test. Check category settings.',guard)
    if set(ux.adb('shell','cmd','notification','list').splitlines())-keys:
        raise RuntimeError('Missing category local test created a new active notification')
    guard()
    _,event=publish_personal(ux,102,'first-low',set(cursors.values()))
    received_without_display(ux,102,event,owners[102],guard)
    deliver(102,'fallback-low',rules)
    guard(); absent(ux,event,owners[102])
    deliver(101,'first-low',rules)
    guard(); absent(ux,event,owners[102])
    # Explicit user Configure (not incoming delivery) is the recovery path.
    ux.tap(_scroll_action(ux,'Configure in Android',APP,'Individual sounds',wait_until))
    wait_until(lambda:_focus(ux,SETTINGS) and ux.candidates('Individual sound '+target[-12:],package=SETTINGS)
               and ux.preferences()==prefs,'same existing category restored with exact retained tone')
    return_rule(ux,wait_until,target,prefs)
    selected_local_test(ux,wait_until,owners[102],target,prefs)
    deliver(102,'first-low',rules)
    guard_state(ux,prefs); absent(ux,event,owners[102])
    deliver(101,'first-low',rules)
    guard_state(ux,prefs); absent(ux,event,owners[102])
    print('Actual missing category, no fallback/recreation, exact blocked receipt & peer, explicit same-tone recovery',flush=True)
