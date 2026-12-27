#!/usr/bin/env python3
"""Draft device-level managed enrollment and actual notification taps.

Uses the strict baseline QA UI primitives. No test-only application hooks.
"""
import argparse
import json
from pathlib import Path
import runpy
import re
import sys
import tempfile
import time
import urllib.request

CONTROL = 'http://127.0.0.1:18767'
REALM = 'https://127.0.0.1:18765'


def control(path, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(CONTROL + path, data=body,
        headers={'Content-Type':'application/json'})
    with opener.open(request,timeout=10) as response:
        return json.load(response)


def wait_state(predicate, label, timeout=90):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        state=control('/stats')
        if predicate(state):
            print('Observed:', label, flush=True)
            return state
        time.sleep(2)
    raise RuntimeError('Not observed: '+label)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture',type=Path)
    parser.add_argument('baseline_script',type=Path)
    parser.add_argument('--serial',default='emulator-5558')
    args=parser.parse_args()
    accounts=json.loads(args.fixture.read_text())['accounts']
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'baseline-view.json'
        path.write_text(json.dumps({'login':accounts[0]['login']}))
        argv=sys.argv
        sys.argv=[str(args.baseline_script),'test',str(path)]
        try: exports=runpy.run_path(str(args.baseline_script))
        finally: sys.argv=argv
    g=exports['smoke'].__globals__
    g['SERIAL']=args.serial
    adb, visible, button, tap, field, wait_for, label=(g[x] for x in ('adb','visible','button','tap','field','wait_for','label'))

    def login(account):
        g['EMAIL']=account['login']['email']; g['data']={'login':account['login']}
        tap(button('Add an account'))
        url=wait_for(lambda n:n.get('package')=='com.zulipmobile' and n.get('class')=='android.widget.EditText','managed realm URL')
        tap(url); adb('shell','input','text',REALM)
        tap(button('Continue'))
        field(0,'username',g['EMAIL']); field(1,'password',g['PASSWORD'])
        tap(button('Log in')); visible('Inbox',90)

    def chooser():
        tap(button('Menu')); tap(button('Switch account')); visible('Choose account')

    def publish(uid, kind):
        response=control('/publish',{'user':uid,'kind':kind})
        if response['sent']!=1 or response['failed']!=0:
            raise RuntimeError('Expected one exact bridge publication')
        print(f'Observed bridge publication account={uid}, case={kind}',flush=True)
        return response

    def notice_keys(event_id):
        # Only count currently active notification keys; do not print raw OS output.
        keys = adb('shell','cmd','notification','list').splitlines()
        return [key for key in keys if 'com.zulipmobile' in key and event_id in key]

    def wait_notice(event_id, expected, timeout=40):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            count=len(notice_keys(event_id))
            if count > 1: raise RuntimeError('Duplicate active notification keys')
            if bool(count)==expected: return
            time.sleep(1)
        raise RuntimeError('Expected current Android notification state not observed')

    def verify_priority(event_id, priority):
        # The Android notification record must belong to this fresh event and
        # use the actual native priority-specific channel, not only raw JSON.
        report=adb('shell','dumpsys','notification','--noredact')
        records=re.split(r'(?m)^\s*NotificationRecord\(', report)
        expected_importance=min(priority,4)
        if not notice_keys(event_id) or not any(event_id in rec and 'com.zulipmobile' in rec
                and f'ntf-message-{priority}' in rec
                and re.search(r'\b(?:mImportance|importance)\s*=\s*'+str(expected_importance)+r'\b', rec)
                for rec in records[1:]):
            raise RuntimeError('Native message priority channel/importance not observed')
        print(f'Observed Android event channel for priority {priority}',flush=True)

    def tap_notification(uid, kind, expected, message_id, *, fresh_read=True):
        before_serial=control('/stats')['numeric_serial']
        # Open the genuine Android notification shade and tap its visible content.
        adb('shell','cmd','statusbar','expand-notifications')
        marker=f'QA bridge {uid} {kind}'
        try:
            node=wait_for(lambda n:n.get('package')=='com.android.systemui' and marker in label(n),
                          f'synthetic system notification account={uid} case={kind}',45)
            tap(node)
            visible(expected,90)
            def exact_read(state):
                for read in state['numeric_reads']:
                    if read['serial'] <= before_serial or read['user'] != uid or read['anchor'] != message_id:
                        continue
                    terms = {term['operator']:term['operand'] for term in read['narrow']}
                    if kind in (1,4,5):
                        if terms.get('channel',terms.get('stream')) == 42 and terms.get('topic') == {1:'qa-topic',4:'Темa QA',5:''}[kind]:
                            return True
                    elif set(terms.get('dm',[])) == ({uid,103} if kind==2 else {101,102,103}):
                        return True
                return False
            if fresh_read:
                wait_state(exact_read, f'exact authenticated account/narrow/anchor case={kind}',20)
        finally:
            adb('shell','cmd','statusbar','collapse')

    adb('shell','am','start','-W','-n',g['APP'])
    visible('Choose account',90)
    login(accounts[0])
    wait_state(lambda s:s['logins']['101']>=1 and s['active']['101']>=1 and s['posts']['101']==0,
               'first account uses real bot history without new DM')
    chooser(); login(accounts[1])
    wait_state(lambda s:s['logins']['102']>=1 and s['active']['102']>=1 and s['posts']['102']==1 and s['history_count']['102']==4,
               'second account requests once and subscribes after real bridge triple')
    # Distinct accounts, real bridge link generation and native notification tap.
    for uid,kind,expected in [(101,1,'QA channel 101'),(102,2,'QA DM 102'),(101,3,'QA group 101'),(102,4,'QA Unicode 102'),(101,5,'QA empty 101')]:
        event = publish(uid,kind)
        wait_notice(event['event_id'], True)
        verify_priority(event['event_id'], {1:2,2:4,3:3,4:2,5:2}[kind])
        tap_notification(uid,kind,expected,event['message_id'])
        wait_notice(event['event_id'], False)
    # Reopen normally after force-stop; both stored enrollments must restore
    # without any repeated enrollment request. This is not a cold tap test.
    before=control('/stats')
    adb('shell','am','force-stop','com.zulipmobile')
    adb('shell','am','start','-W','-n',g['APP'])
    wait_state(lambda s: all(s['subscriptions'][uid]>before['subscriptions'][uid] for uid in ('101','102'))
               and s['posts']=={'101':0,'102':1},'both subscriptions restore without enrollment DM',120)
    print('Managed two-account enrollment and bridge notification tap smoke PASS',flush=True)

    # Verified event delivery after actual restart, then disconnect one account
    # while the other stays connected. Publish into the synthetic ntfy cache.
    event=publish(102,2)
    wait_notice(event['event_id'],True)
    tap_notification(102,2,'QA DM 102',event['message_id'],fresh_read=False)
    wait_notice(event['event_id'],False)
    before=control('/stats')
    control('/stream-control',{'user':101,'pause':True})
    try:
        wait_state(lambda s:s['active']['101']==0 and s['active']['102']>=1,'one account stream disconnected, other stays active',30)
        event=publish(101,1)
        if notice_keys(event['event_id']): raise RuntimeError('Offline notification unexpectedly delivered before reconnect')
    finally:
        control('/stream-control',{'user':101,'pause':False})
    wait_state(lambda s:s['subscriptions']['101']>before['subscriptions']['101'] and s['active']['101']>=1,'subscription restored after transport outage',120)
    wait_notice(event['event_id'],True)
    tap_notification(101,1,'QA channel 101',event['message_id'],fresh_read=False)
    wait_notice(event['event_id'],False)
    replay=control('/replay',{'user':101,'event_id':event['event_id']})
    if not replay['ok'] or replay['queued']<1: raise RuntimeError('Replay not enqueued on an active connection')
    # The original was auto-cancelled by tapping it; a duplicate would now
    # create a fresh visible notification, rather than merely replacing a row.
    for _ in range(8):
        if notice_keys(event['event_id']): raise RuntimeError('Duplicate resurfaced after replay')
        time.sleep(1)
    sentinel=publish(101,2)
    wait_notice(sentinel['event_id'],True)
    tap_notification(101,2,'QA DM 101',sentinel['message_id'],fresh_read=False)
    wait_notice(sentinel['event_id'],False)
    if notice_keys(event['event_id']): raise RuntimeError('Duplicate resurfaced by next live delivery')
    print('Managed transport interruption, cached recovery, same-ID replay and fresh sentinel PASS',flush=True)

    # Explicitly exercise real Android permission state on the disposable device.
    # This is pm grant/revoke QA, not proof of the user-facing permission dialog.
    before=control('/stats')
    adb('shell','pm','revoke','com.zulipmobile','android.permission.POST_NOTIFICATIONS')
    try:
        package_state=adb('shell','dumpsys','package','com.zulipmobile')
        if not re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=false',package_state):
            raise RuntimeError('Real notification permission denial not observed')
        adb('shell','am','start','-W','-n',g['APP'])
        wait_state(lambda s:s['subscriptions']['101']>before['subscriptions']['101'] and s['active']['101']>=1,'receiver active after real permission revoke',120)
        package_state=adb('shell','dumpsys','package','com.zulipmobile')
        if not re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=false',package_state):
            raise RuntimeError('Permission was no longer denied before publish')
        event=publish(101,1)
        for _ in range(8):
            if notice_keys(event['event_id']): raise RuntimeError('Notification displayed with denied permission')
            time.sleep(1)
        package_state=adb('shell','dumpsys','package','com.zulipmobile')
        if not re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=false',package_state):
            raise RuntimeError('Permission denial not retained during publish')
    finally:
        adb('shell','pm','grant','com.zulipmobile','android.permission.POST_NOTIFICATIONS')
    package_state=adb('shell','dumpsys','package','com.zulipmobile')
    if not re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=true',package_state):
        raise RuntimeError('Real notification permission regrant not observed')
    adb('shell','am','start','-W','-n',g['APP'])
    wait_state(lambda s:s['active']['101']>=1 and s['active']['102']>=1,'both subscriptions after permission regrant',120)
    event=publish(101,1)
    wait_notice(event['event_id'],True)
    tap_notification(101,1,'QA channel 101',event['message_id'],fresh_read=False)
    wait_notice(event['event_id'],False)
    print('Managed Android permission revoke/regrant and fresh delivery PASS',flush=True)

    # Screen-off / background must be observed before the notification arrives.
    adb('shell','input','keyevent','KEYCODE_HOME')
    adb('shell','svc','power','stayon','false')
    adb('shell','locksettings','set-disabled','false')
    adb('shell','input','keyevent','KEYCODE_SLEEP')
    try:
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            power=adb('shell','dumpsys','power')
            policy=adb('shell','dumpsys','window','policy')
            keyguard=policy[policy.rfind('KeyguardServiceDelegate'):]
            if 'mWakefulness=Asleep' in power and (re.search(r'\bshowing=true\b',keyguard) or 'mShowingLockscreen=true' in policy):
                break
            time.sleep(1)
        else: raise RuntimeError('Locked-screen state not actually observed')
        event=publish(102,2)
        wait_notice(event['event_id'],True)
        print('Managed notification delivered with actual locked screen/background PASS',flush=True)
    finally:
        adb('shell','input','keyevent','KEYCODE_WAKEUP')
        adb('shell','wm','dismiss-keyguard')
        adb('shell','svc','power','stayon','true')
    tap_notification(102,2,'QA DM 102',event['message_id'],fresh_read=False)
    wait_notice(event['event_id'],False)

    # Check only counts of exact ephemeral topic/ntfy URL canaries in captured
    # device logs; no raw logcat, topic or URL is emitted or retained.
    canaries=control('/audit')
    log=adb('logcat','-d',timeout=25)
    if any(secret in log for secret in [*canaries['topics'],canaries['endpoint']]):
        raise RuntimeError('Synthetic ntfy capability or endpoint appeared in device logs')
    print('Device log exact synthetic topic/ntfy endpoint canary scan: zero matches',flush=True)
    print('Remaining scenarios require separate evidence: user-facing permission dialog, true cold tap, logout/relogin, no-cache and negative paths.',flush=True)


if __name__=='__main__':
    main()
