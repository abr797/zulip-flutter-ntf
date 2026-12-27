#!/usr/bin/env python3
"""Draft device-level managed enrollment and actual notification taps.

Uses the strict baseline QA UI primitives. No test-only application hooks.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import runpy
import re
import sys
import subprocess
import tempfile
import time
import urllib.request
from foreground_probe import probe
from sequential_qa import ALL_SUITES

CONTROL = 'http://127.0.0.1:18767'
REALM = 'https://127.0.0.1:18765'


class QaBlocked(RuntimeError):
    """An actual case prerequisite or test transport could not be established."""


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


def is_realm_header(node, label):
    # Pinned _MainMenuHeader is a GestureDetector with the realm name and
    # avatar semantics, not an accessibility button labelled Switch account.
    return (node.get('package') == 'com.zulipmobile'
            and node.get('class') == 'android.view.View'
            and label(node).splitlines()[-1:] == ['QA Managed'])


def valid_bounds(node):
    bounds=[int(v) for v in re.findall(r'\d+',node.get('bounds',''))]
    return bounds if len(bounds)==4 and bounds[2]>bounds[0] and bounds[3]>bounds[1] else None


def notification_target(candidates, marker, label):
    """Find exact text, then the innermost clickable SystemUI row containing it."""
    matches=[]
    accepted={marker, '**QA Sender:** '+marker}
    parents={child:parent for parent in candidates for child in parent if child.tag=='node'}
    for node in candidates:
        if node.get('package') != 'com.android.systemui':
            continue
        direct=node.get('text','') in accepted
        if not direct and not accepted.intersection(label(node).splitlines()):
            continue
        bounds=valid_bounds(node)
        if bounds is None: continue
        area=(bounds[2]-bounds[0])*(bounds[3]-bounds[1])
        matches.append((not direct,area,node))
    for _,_,text in sorted(matches,key=lambda item:item[:2]):
        candidate=text
        while candidate is not None and candidate.get('package')=='com.android.systemui':
            if candidate.get('clickable')=='true' and valid_bounds(candidate):
                # Never tap a broad group/shade container containing another
                # synthetic notification in place of this exact event row.
                markers={m for n in candidate.iter('node') for m in
                         re.findall(r'QA (?:bridge \d+ \d+|negative [a-z-]+)',label(n))}
                if markers <= {marker}: return candidate
                break
            candidate=parents.get(candidate)
    return None


def notification_body(row,marker):
    """Only an unambiguous exact text body bounded by the validated clickable row."""
    outer=valid_bounds(row)
    if outer is None: return None
    bodies=[]
    for node in row.iter('node'):
        bounds=valid_bounds(node)
        if node.get('package')!='com.android.systemui' or node.get('text','') not in {marker,'**QA Sender:** '+marker} or bounds is None:
            continue
        if outer[0]<=bounds[0]<bounds[2]<=outer[2] and outer[1]<=bounds[1]<bounds[3]<=outer[3]:
            bodies.append(node)
    return bodies[0] if len(bodies)==1 else None


def focused_window(report):
    """Report only the foreground window class, never raw window data."""
    match=re.search(r'(?m)^\s*mCurrentFocus=(.+)$',report)
    if not match: return 'unreported'
    value=match[1]
    if 'NotificationShade' in value or 'StatusBar' in value or 'com.android.systemui/' in value: return 'systemui'
    if 'com.zulipmobile/' in value: return 'app'
    if 'launcher' in value.lower(): return 'launcher'
    if value.strip()=='null': return 'unreported'
    return 'other'


def other_click_counts(before,after,key):
    fresh=list((Counter(after.splitlines())-Counter(before.splitlines())).elements())
    clicks=[line for line in fresh if 'NotificationClicker' in line and 'CLICK ' in line and key not in line]
    return {'other_app_owned_clicks':sum('|com.zulipmobile|' in line for line in clicks),
            'other_clicks':sum('|com.zulipmobile|' not in line for line in clicks)}


def display_size(report):
    sizes=re.findall(r'(?m)^\s*(?:Physical|Override) size:\s*(\d+)x(\d+)\s*$',report)
    if not sizes: raise RuntimeError('Actual Android display size not observed')
    width,height=map(int,sizes[-1])
    if width<200 or height<200: raise RuntimeError('Invalid Android display size')
    return width,height


def pending_activity_state(report,event_id):
    records=re.split(r'(?m)^\s*(?:#\d+:\s*)?PendingIntentRecord\{',report)
    for record in records[1:]:
        if 'com.zulipmobile' not in record or not re.search(r'/ntf/[0-9a-f]{64}/'+re.escape(event_id)+r'\b',record):
            continue
        state={}
        for field in ('sent','canceled'):
            match=re.search(r'\b'+field+r'=(true|false)\b',record)
            state[field]=match[1] if match else 'unreported'
        return state
    return {'sent':'record_missing','canceled':'record_missing'}


def interaction_delta(before, after, key):
    """Match only the exact active notice key; report no raw SystemUI logs."""
    fresh=list((Counter(after.splitlines())-Counter(before.splitlines())).elements())
    matching=[line for line in fresh if key in line and ('NotificationClicker' in line or 'NotifActivityStarter' in line)]
    results=[]
    for line in matching:
        if '(5/5)' in line:
            result=re.search(r'with result code (-?\d+)',line)
            if result: results.append(int(result[1]))
    return {'buffer_observed':'NotifInteractionLog' in after,
        'clicks':sum('CLICK '+key in line for line in matching),
        'stages':sorted({int(stage) for line in matching for stage in re.findall(r'\(([1-5])/5\)',line)}),
        'results':results,'ignored':sum('Ignoring click' in line for line in matching),
        'unscoped_send_errors':sum('Sending contentIntentFailed:' in line and 'NotifActivityStarter' in line for line in fresh)}


def exact_app_pids(report):
    """Only exact QA app process names, never app-like/system process names."""
    return [int(parts[0]) for line in report.splitlines()
            if len(parts:=line.split())==2 and parts[0].isdigit()
            and int(parts[0])>1 and parts[1]=='com.zulipmobile']


def pending_intent_state(report,event_id):
    records=re.split(r'(?m)^\s*NotificationRecord\(',report)
    for record in records[1:]:
        if not re.search(r'ntf-message:[0-9a-f]{64}:'+re.escape(event_id)+r'\b',record) or 'com.zulipmobile' not in record:
            continue
        match=re.search(r'\bcontentIntent\s*=\s*(\S+)',record)
        return 'unreported' if not match else 'absent' if match[1]=='null' else 'present' if match[1].startswith('PendingIntent') else 'unreported'
    return 'record_missing'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture',type=Path)
    parser.add_argument('baseline_script',type=Path)
    parser.add_argument('--serial',default='emulator-5560')
    parser.add_argument('--suite',required=True,choices=ALL_SUITES)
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
        tap(button('Menu'))
        header=wait_for(lambda n:is_realm_header(n,label),'managed realm header (switch account)')
        tap(header); visible('Choose account')

    foreground_failures=[]
    def wait_foreground(label, timeout=30):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            try:
                state=probe(adb)
            except (OSError, subprocess.SubprocessError, RuntimeError):
                state=None
            if state==(True,True,True):
                print("Observed actual foreground service and service notification: "+label,flush=True)
                return
            time.sleep(1)
        foreground_failures.append(label)
        print("FAIL: managed foreground service/notice not observed: "+label,flush=True)

    def publish(uid, kind, *, cache=True):
        response=control('/publish',{'user':uid,'kind':kind,'cache':cache})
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

    def open_shade():
        # Use the same physical drag a user performs, instead of assuming
        # statusbar's programmatic expansion is an equivalent touch state.
        adb('shell','cmd','statusbar','collapse')
        width,height=display_size(adb('shell','wm','size'))
        x=str(width//2)
        adb('shell','input','touchscreen','swipe',x,'2',x,str(height*3//4),'450')

    def find_clickable_notice(marker):
        deadline=time.monotonic()+35
        candidates=[]
        while time.monotonic()<deadline:
            candidates=g['nodes']()
            node=notification_target(candidates,marker,label)
            if node is not None: return node
            time.sleep(1)
        systemui=[n for n in candidates if n.get('package')=='com.android.systemui']
        matching=[n for n in systemui if marker in label(n)]
        print(f'SystemUI selector diagnostic: nodes={len(systemui)}, marker_substring_nodes={len(matching)}',flush=True)
        parents={child:parent for parent in candidates for child in parent if child.tag=='node'}
        node=next((n for n in matching if marker in n.get('text','')),None)
        while node is not None and node.get('package')=='com.android.systemui':
            print('SystemUI matching ancestry: class='+str(node.get('class'))+
                  ', clickable='+str(node.get('clickable'))+', bounds='+str(node.get('bounds')),flush=True)
            node=parents.get(node)
        raise RuntimeError('Exact clickable synthetic SystemUI notification target not observed')

    def interaction_log():
        # AOSP API33's exact interaction stages. Never emit raw keys or logs.
        try:
            return adb('shell','dumpsys','activity','service','com.android.systemui/.SystemUIService','NotifInteractionLog',timeout=15)
        except (OSError, subprocess.SubprocessError):
            return ''

    def home():
        report=adb('shell','cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.HOME')
        components=re.findall(r'(?m)^([a-zA-Z0-9_.]+)/[^\s]+$',report)
        if not components or components[-1]=='com.zulipmobile': raise RuntimeError('Actual HOME activity not resolved')
        adb('shell','input','keyevent','KEYCODE_HOME')
        wait_for(lambda n:n.get('package')==components[-1],'resolved Android launcher foreground',30)

    def tap_notification(uid, kind, expected, message_id, *, fresh_read=True, current_event_id, require_cold=False):
        before_serial=control('/stats')['numeric_serial']
        marker=f'QA bridge {uid} {kind}'
        has_dispatch=lambda data: any(current_event_id in line and 'com.zulipmobile' in line
            and ('new_intent' in line or 'create_activity' in line) for line in data.splitlines())
        try:
            for attempt in range(2):
                open_shade()
                record=adb('shell','dumpsys','notification','--noredact')
                content=pending_intent_state(record,current_event_id)
                print('Notification contentIntent state: '+content,flush=True)
                if content in ('record_missing','absent'): raise RuntimeError('Positive notification has no active contentIntent')
                keys=notice_keys(current_event_id)
                if len(keys)!=1: raise RuntimeError('Exact active notification key not observed')
                before_interaction=interaction_log()
                before_pending=pending_activity_state(adb('shell','dumpsys','activity','intents'),current_event_id)
                print('Scoped PendingIntent before physical tap: '+str(before_pending),flush=True)
                try: before_dispatch=adb('logcat','-d','-b','events',timeout=15)
                except (OSError, subprocess.SubprocessError): before_dispatch=''
                # Re-observe the actual row immediately before sending input.
                node=find_clickable_notice(marker)
                bounds=valid_bounds(node)
                print('Exact clickable SystemUI target: class='+str(node.get('class'))+
                      ', resource-id='+str(node.get('resource-id'))+', bounds='+str(bounds),flush=True)
                body=notification_body(node,marker)
                if body is None: raise QaBlocked('Exact unique notification body unavailable for new physical touch')
                body_bounds=valid_bounds(body)
                focus=focused_window(adb('shell','dumpsys','window',timeout=15))
                print('Before physical touch: focus='+focus+', exact body bounds='+str(body_bounds),flush=True)
                if focus in {'launcher','app','other'}:
                    raise QaBlocked('Shade focus lost after observing notification')
                # The exact text body is inside the verified clickable row, not
                # its potentially overlapping expand/control area.
                x,y=str((body_bounds[0]+body_bounds[2])//2),str((body_bounds[1]+body_bounds[3])//2)
                if require_cold and exact_app_pids(adb('shell','ps','-A','-o','PID,NAME')):
                    raise RuntimeError('QA app process exists immediately before cold tap')
                if attempt==0:
                    adb('shell','input','touchscreen','tap',x,y)
                else:
                    # Bounded repeat only if first touch had no dispatch or
                    # numeric read. A short same-point press is a real touch,
                    # not a forged intent or security bypass.
                    adb('shell','input','touchscreen','swipe',x,y,x,y,'100')
                try:
                    wait_notice(current_event_id,False,timeout=12)
                    dispatched=True
                except RuntimeError:
                    dispatched=False
                try: after_dispatch=adb('logcat','-d','-b','events',timeout=15)
                except (OSError, subprocess.SubprocessError): after_dispatch=''
                after_pending=pending_activity_state(adb('shell','dumpsys','activity','intents'),current_event_id)
                after_interaction=interaction_log()
                trace=interaction_delta(before_interaction,after_interaction,keys[0].strip())
                alternatives=other_click_counts(before_interaction,after_interaction,keys[0].strip())
                print('Scoped SystemUI interaction: '+str(trace)+', other click counts='+str(alternatives),flush=True)
                print('After physical touch focus='+focused_window(adb('shell','dumpsys','window',timeout=15)),flush=True)
                correlated=has_dispatch(after_dispatch) and not has_dispatch(before_dispatch)
                reads=control('/stats')['numeric_serial']-before_serial
                print(f'Tap diagnostic attempt={attempt+1}: auto_cancel={dispatched}, activity_event_correlated={correlated}, fresh_numeric_reads={reads}, pending={after_pending}',flush=True)
                if dispatched:
                    visible(expected,90)
                    break
                current=g['nodes']()
                print('After physical touch: SystemUI nodes='+str(sum(n.get('package')=='com.android.systemui' for n in current))+
                      ', app nodes='+str(sum(n.get('package')=='com.zulipmobile' for n in current))+
                      ', clickable marker='+str(notification_target(current,marker,label) is not None),flush=True)
                # Never re-tap a notice after any evidence of real dispatch.
                if attempt or correlated or reads or any(alternatives.values()) or trace['clicks'] or trace['stages'] or after_pending['sent']=='true' or after_pending['canceled']=='true' or (before_pending['sent']!='record_missing' and after_pending['sent']=='record_missing') or len(notice_keys(current_event_id))!=1:
                    raise RuntimeError('Actual notification dispatch/auto-cancel not observed')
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

    def permission_cycle(with_tap=True):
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
        if with_tap:
            tap_notification(101,1,'QA channel 101',event['message_id'],fresh_read=False,current_event_id=event['event_id'])
            wait_notice(event['event_id'],False)
        print('Managed Android permission revoke/regrant and fresh delivery PASS',flush=True)

    def locked_delivery(with_tap=True):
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
        if with_tap:
            tap_notification(102,2,'QA DM 102',event['message_id'],fresh_read=False,current_event_id=event['event_id'])
            wait_notice(event['event_id'],False)

    def no_cache_recovery(with_tap=True):
        # A transport with no retained event cannot recover it; verify that the
        # next live event is still delivered after disconnect/reconnect.
        before=control('/stats')
        control('/stream-control',{'user':101,'pause':True})
        try:
            wait_state(lambda s:s['active']['101']==0,'no-cache account disconnected')
            dropped=publish(101,1,cache=False)
            if notice_keys(dropped['event_id']): raise RuntimeError('Uncached event delivered while disconnected')
        finally:
            control('/stream-control',{'user':101,'pause':False})
        wait_state(lambda s:s['active']['101']>=1 and s['subscriptions']['101']>before['subscriptions']['101'] and s['since_history']['101'][-1]=='event','no-cache account reconnected using event cursor',120)
        sentinel=publish(101,2)
        wait_notice(sentinel['event_id'],True)
        for _ in range(5):
            if notice_keys(dropped['event_id']): raise RuntimeError('Uncached missed event unexpectedly delivered')
            time.sleep(1)
        if with_tap:
            tap_notification(101,2,'QA DM 101',sentinel['message_id'],fresh_read=False,current_event_id=sentinel['event_id'])
            wait_notice(sentinel['event_id'],False)
        print('Uncached outage loss and fresh live recovery observed',flush=True)

    def security_audit():
        # Check only counts of exact ephemeral topic/ntfy URL canaries in captured
        # device logs; no raw logcat, topic or URL is emitted or retained.
        canaries=control('/audit')
        log=adb('logcat','-d',timeout=25)
        secrets=[*canaries['topics'],canaries['endpoint'],*canaries['clicks'],*canaries['previews'],*canaries['credentials']]
        if not all(canaries[k] for k in ('topics','clicks','previews','credentials')):
            raise RuntimeError('Incomplete synthetic security audit canaries')
        if any(secret in log for secret in secrets):
            raise RuntimeError('Synthetic topic/endpoint/click/preview/credential in device logs')
        # The notification preview belongs in Android notification records, not in
        # its PendingIntent request data. Inspect intent records only, in memory.
        intents=adb('shell','dumpsys','activity','intents',timeout=25)
        if 'com.zulipmobile' not in intents: raise RuntimeError('App PendingIntent records not observed for audit')
        if any(secret in intents for secret in secrets):
            raise RuntimeError('Synthetic topic/endpoint/click/preview/credential in PendingIntent records')
        print('Device log and PendingIntent exact synthetic capability/click/preview/credential canary scan: zero matches',flush=True)

    def independent_dedup(uid,kind,event):
        if event is None or len(notice_keys(event['event_id']))!=1:
            raise RuntimeError('Original notification not retained for independent dismissal')
        try:
            open_shade()
            node=find_clickable_notice(f'QA bridge {uid} {kind}')
            x1,y1,x2,y2=valid_bounds(node)
            # Keep gesture away from system back edges; drag a substantial
            # distance from within the exact row rather than to the screen edge.
            focus=focused_window(adb('shell','dumpsys','window',timeout=15))
            print('Before manual dismissal: focus='+focus,flush=True)
            if focus in {'launcher','app','other'}: raise QaBlocked('Shade focus lost before manual dismissal')
            y=str((y1+y2)//2)
            adb('shell','input','touchscreen','swipe',str(x1+(x2-x1)//8),y,str(x1+7*(x2-x1)//8),y,'350')
            wait_notice(event['event_id'],False)
            print('Actual notification removal observed before replay',flush=True)
        finally:
            adb('shell','cmd','statusbar','collapse')
        replay=control('/replay',{'user':uid,'event_id':event['event_id']})
        if not replay['ok'] or replay['queued']<1: raise RuntimeError('Independent same-ID replay not queued')
        for _ in range(8):
            if notice_keys(event['event_id']): raise RuntimeError('Duplicate resurfaced after manual dismissal')
            time.sleep(1)
        sentinel=publish(uid,2 if kind!=2 else 1)
        wait_notice(sentinel['event_id'],True)
        if notice_keys(event['event_id']): raise RuntimeError('Duplicate resurfaced on next live delivery')

    def logout_isolation(with_tap=True):
        adb('shell','am','start','-W','-n',g['APP'])
        visible('Inbox',30)
        # Capture actual account-specific notification tag keys and encrypted
        # native files, without printing their bytes or account hashes.
        outstanding={uid:publish(uid,2) for uid in (101,102)}
        keys={}
        for uid,event in outstanding.items():
            wait_notice(event['event_id'],True)
            matches=re.findall(r'ntf-message:([0-9a-f]{64}):'+event['event_id'],notice_keys(event['event_id'])[0])
            if len(matches)!=1: raise RuntimeError('Account-specific native notification tag not observed')
            keys[uid]=matches[0]
        if keys[101]==keys[102]: raise RuntimeError('Account keys not isolated')
        def encrypted_files(account_key):
            records={}
            for directory in ('ntf','ntf-delivery'):
                path='no_backup/'+directory+'/'+account_key
                raw=subprocess.run(['adb','-s',args.serial,'exec-out','run-as','com.zulipmobile','cat',path],
                                   capture_output=True,timeout=10,check=False)
                if raw.returncode==0 and len(raw.stdout)>28: records[directory]=raw.stdout
            return records
        def files_absent(account_key):
            for directory in ('ntf','ntf-delivery'):
                for suffix in ('','.bak','.new'):
                    result=subprocess.run(['adb','-s',args.serial,'shell','run-as','com.zulipmobile','test','!','-e',
                                           'no_backup/'+directory+'/'+account_key+suffix],capture_output=True,timeout=10)
                    if result.returncode!=0: return False
            return True
        audit=control('/audit')
        initial={uid:encrypted_files(key) for uid,key in keys.items()}
        for records in initial.values():
            if set(records)!={'ntf','ntf-delivery'}: raise RuntimeError('Encrypted enrollment/checkpoint files not observed')
            if any(v.encode() in raw for raw in records.values() for v in [*audit['topics'],audit['endpoint']]):
                raise RuntimeError('Plaintext synthetic capability in native account files')
        chooser()
        row=wait_for(lambda n:accounts[0]['login']['email'] in label(n),'first synthetic account row')
        def center_y(n):
            a=[int(x) for x in re.findall(r'\d+',n.get('bounds',''))]
            return (a[1]+a[3])//2
        menus=[n for n in g['nodes']() if n.get('package')=='com.zulipmobile' and label(n)=='Show menu' and n.get('clickable')=='true']
        if not menus: raise RuntimeError('Account menu not observed')
        menu=min(menus,key=lambda n:abs(center_y(n)-center_y(row)))
        if abs(center_y(menu)-center_y(row))>80: raise RuntimeError('Account menu not aligned to target row')
        tap(menu); tap(button('Log out')); visible('Log out?'); tap(button('Log out'))
        wait_state(lambda s:s['active']['101']==0 and s['active']['102']>=1,'first account unsubscribed, second unaffected',90)
        wait_foreground('one managed account after logout')
        wait_notice(outstanding[101]['event_id'],False)
        wait_notice(outstanding[102]['event_id'],True)
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            if files_absent(keys[101]) and not any(accounts[0]['login']['email'] in label(n) for n in g['nodes']()): break
            time.sleep(1)
        else: raise RuntimeError('Logged-out account record/AtomicFile files not removed')
        if encrypted_files(keys[102])!=initial[102]: raise RuntimeError('Other account ciphertext/checkpoint changed during logout')
        offline=publish(101,2)
        other=publish(102,1)
        wait_notice(other['event_id'],True)
        if notice_keys(offline['event_id']): raise RuntimeError('Logged-out account received new event')
        visible('Choose account'); before=control('/stats')['subscriptions']['101']; login(accounts[0])
        wait_state(lambda s:s['logins']['101']>=2 and s['active']['101']>=1 and s['posts']=={'101':0,'102':1} and len(s['since_history']['101'])>before and s['since_history']['101'][before]=='none',
                   're-login uses history, new first subscription, no repeated enrollment DM',120)
        fresh=publish(101,1)
        wait_notice(fresh['event_id'],True)
        match=re.findall(r'ntf-message:([0-9a-f]{64}):'+fresh['event_id'],notice_keys(fresh['event_id'])[0])
        if len(match)!=1 or match[0] in keys.values() or set(encrypted_files(match[0]))!={'ntf','ntf-delivery'}:
            raise RuntimeError('Re-login did not create an isolated account lifetime')
        if notice_keys(outstanding[101]['event_id']) or notice_keys(offline['event_id']): raise RuntimeError('Logged-out notification reappeared')
        print('Real logout/re-login, account lifetime/ciphertext/checkpoint and other account isolation PASS',flush=True)
        if with_tap:
            tap_notification(101,1,'QA channel 101',fresh['message_id'],fresh_read=True,current_event_id=fresh['event_id'])
            wait_notice(fresh['event_id'],False)
            print('Actual notification tap after re-login PASS',flush=True)

    def enroll():
        adb('shell','am','start','-W','-n',g['APP'])
        # Fresh permission state: observe and grant through the actual OS dialog.
        permission=wait_for(lambda n:n.get('package') in {'com.android.permissioncontroller','com.google.android.permissioncontroller'}
            and n.get('resource-id','').endswith(':id/permission_allow_button') and n.get('clickable')=='true',
            'Android user-facing notification permission prompt',90)
        tap(permission)
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=true',adb('shell','dumpsys','package','com.zulipmobile')): break
            time.sleep(1)
        else: raise RuntimeError('Android permission grant not observed after real prompt')
        visible('Choose account',90)
        login(accounts[0])
        wait_state(lambda s:s['logins']['101']>=1 and s['active']['101']>=1 and s['posts']['101']==0,
                   'first account uses real bot history without new DM')
        wait_foreground('one managed account')
        seeded=control('/seed-invalid-enrollment',{})['count']
        if seeded<20: raise RuntimeError('Negative enrollment fixture not seeded')
        chooser(); login(accounts[1])
        wait_state(lambda s:s['logins']['102']>=1 and s['posts']['102']==1 and s['subscriptions']['102']==0 and s['active']['102']==0,
                   'invalid history rejected and one real request pending')
        for _ in range(7):
            state=control('/stats')
            if state['posts']['102']!=1 or state['subscriptions']['102']!=0 or state['active']['102']!=0:
                raise RuntimeError('Invalid enrollment history activated/repeated request')
            time.sleep(1)
        released=control('/release-enrollment',{})
        if not released['ok'] or released['count']!=seeded+4: raise RuntimeError('Exact bridge reply not released')
        wait_state(lambda s:s['logins']['102']>=1 and s['active']['102']>=1 and s['posts']['102']==1 and s['history_count']['102']==seeded+4,
                   'second account requests once and subscribes only after valid real bridge triple')
        wait_foreground('two managed accounts')

    def cached_recovery():
        # Reopen normally after force-stop; both stored enrollments must restore
        # without any repeated enrollment request. This is not a cold tap test.
        before=control('/stats')
        adb('shell','am','force-stop','com.zulipmobile')
        stopped=adb('shell','dumpsys','package','com.zulipmobile')
        if not re.search(r'\bstopped=true\b',stopped): raise RuntimeError('Force-stopped OS state not observed')
        wait_state(lambda s:s['active']=={'101':0,'102':0},'both streams closed after real force-stop',60)
        queued=publish(102,2)
        for _ in range(5):
            if notice_keys(queued['event_id']): raise RuntimeError('Notification received while force-stopped')
            time.sleep(1)
        adb('shell','am','start','-W','-n',g['APP'])
        wait_state(lambda s: all(s['subscriptions'][uid]>before['subscriptions'][uid] for uid in ('101','102'))
                   and s['posts']=={'101':0,'102':1},'both subscriptions restore without enrollment DM',120)
        wait_notice(queued['event_id'],True)
        tap_notification(102,2,'QA DM 102',queued['message_id'],fresh_read=True,current_event_id=queued['event_id'])
        wait_notice(queued['event_id'],False)
        print('Managed two-account enrollment, real force-stop and cached recovery after reopen PASS',flush=True)

        # Verified event delivery after actual restart, then disconnect one account
        # while the other stays connected. Publish into the synthetic ntfy cache.
        event=publish(102,2)
        wait_notice(event['event_id'],True)
        tap_notification(102,2,'QA DM 102',event['message_id'],fresh_read=True,current_event_id=event['event_id'])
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
        tap_notification(101,1,'QA channel 101',event['message_id'],fresh_read=False,current_event_id=event['event_id'])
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
        tap_notification(101,2,'QA DM 101',sentinel['message_id'],fresh_read=False,current_event_id=sentinel['event_id'])
        wait_notice(sentinel['event_id'],False)
        if notice_keys(event['event_id']): raise RuntimeError('Duplicate resurfaced by next live delivery')
        print('Managed transport interruption, cached recovery, same-ID replay and fresh sentinel PASS',flush=True)

    def foreground_app():
        activity=adb('shell','dumpsys','activity','activities')
        return any('com.zulipmobile/' in line for line in activity.splitlines()
                   if 'topResumedActivity' in line or 'mResumedActivity' in line)

    def background_activity():
        for _ in range(8):
            if not foreground_app(): break
            adb('shell','input','keyevent','KEYCODE_BACK')
            time.sleep(1)
        if foreground_app(): raise RuntimeError('Could not return to launcher')
        report=adb('shell','dumpsys','activity','activities')
        launcher=any(('com.android.launcher3/' in line or 'com.google.android.apps.nexuslauncher/' in line)
            for line in report.splitlines() if 'topResumedActivity' in line or 'mResumedActivity' in line)
        cold_activity=launcher and not any('ActivityRecord{' in line and 'com.zulipmobile/' in line
            for line in report.splitlines())
        if not cold_activity:
            raise QaBlocked('Actual launcher without live app ActivityRecord not observed')
        event=publish(101,3)
        wait_notice(event['event_id'],True)
        tap_notification(101,3,'QA group 101',event['message_id'],fresh_read=True,current_event_id=event['event_id'])
        wait_notice(event['event_id'],False)
        print('Real notification reopened app from background; launcher observed='+str(launcher)+'; cold Activity observed='+str(cold_activity),flush=True)

    def cold_process():
        # A real cold process tap requires a posted OS notice and no live app
        # process before tapping. Never force-stop: Android then removes notices
        # and disallows delivery until explicit launch. Only the disposable API33
        # emulator and debuggable app's own UID are eligible for this probe.
        if args.serial!='emulator-5560' or adb('shell','getprop','ro.build.version.sdk').strip()!='33':
            raise RuntimeError('Cold process probe requires the isolated API33 QA device')
        adb('shell','input','keyevent','KEYCODE_HOME')
        cold=publish(102,2)
        wait_notice(cold['event_id'],True)
        def app_pids():
            return exact_app_pids(adb('shell','ps','-A','-o','PID,NAME'))
        pids=app_pids()
        if len(pids)!=1: raise RuntimeError('Expected exactly one QA app process before cold tap')
        # run-as confines the signal to the debuggable application UID; no root,
        # force-stop or modification of Android security state.
        adb('shell','run-as','com.zulipmobile','kill','-9',str(pids[0]))
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if not app_pids(): break
            time.sleep(1)
        else: raise RuntimeError('QA app process did not stop')
        if re.search(r'\bstopped=true\b',adb('shell','dumpsys','package','com.zulipmobile')):
            raise RuntimeError('Cold process test unexpectedly force-stopped the package')
        wait_notice(cold['event_id'],True)
        if app_pids(): raise RuntimeError('QA app process restarted before genuine notification tap')
        tap_notification(102,2,'QA DM 102',cold['message_id'],fresh_read=True,current_event_id=cold['event_id'],require_cold=True)
        wait_notice(cold['event_id'],False)
        if not app_pids() or pids[0] in app_pids(): raise RuntimeError('New process not observed after real tap')
        wait_state(lambda s:s['active']['101']>=1 and s['active']['102']>=1 and s['posts']=={'101':0,'102':1},
                   'both subscriptions restored after real cold process tap',120)
        print('Genuine OS notification opens cold app process and exact account/narrow/anchor PASS',flush=True)

    def tap_negative(case, expected):
        uid=102 # freshly enrolled, current synthetic account
        event=control('/negative',{'user':uid,'case':case})
        if not event['sent']: raise RuntimeError('Negative event publication failed')
        wait_notice(event['event_id'],True)
        before=control('/stats')['numeric_serial']
        open_shade()
        try:
            marker=f'QA negative {case}'
            if case=='absent':
                # No click intent is deliberately non-actionable. Touch its
                # exact body, not a clickable container for a different notice.
                node=wait_for(lambda n:n.get('package')=='com.android.systemui' and n.get('text')==marker,
                              'exact nonactionable negative notification body',45)
            else:
                deadline=time.monotonic()+45
                while time.monotonic()<deadline:
                    node=notification_target(g['nodes'](),marker,label)
                    if node is not None: break
                    time.sleep(1)
                else: raise RuntimeError('Exact clickable negative notification target not observed')
                node=notification_body(node,marker)
                if node is None: raise QaBlocked('Exact negative body unavailable')
            focus=focused_window(adb('shell','dumpsys','window',timeout=15))
            print('Before negative physical touch: focus='+focus,flush=True)
            if focus in {'launcher','app','other'}: raise QaBlocked('Shade focus lost before negative touch')
            tap(node)
            if expected: visible(expected,45)
        finally: adb('shell','cmd','statusbar','collapse')
        if case in {'deleted','inaccessible'}:
            wait_state(lambda s:any(r['serial']>before and r['user']==uid and r['anchor']==event['message_id']
                and any(t['operator'] in {'channel','stream'} and t['operand']==(42 if case=='deleted' else 4242) for t in r['narrow'])
                for r in s['numeric_reads']), 'negative numeric anchor '+case,25)
        else:
            for _ in range(5):
                if control('/stats')['numeric_serial']!=before:
                    raise RuntimeError('Wrong/absent click caused numeric anchor read')
                time.sleep(1)
            if case=='absent': wait_notice(event['event_id'],True)
        if not foreground_app(): raise RuntimeError('Negative tap opened an external activity')
        if case in {'absent','wrong','wrong-account','malformed'}:
            if expected:
                adb('shell','input','keyevent','KEYCODE_BACK')
            visible('Inbox',20)
        print('Negative notification case observed: '+case,flush=True)
        if case!='absent': wait_notice(event['event_id'],False)


    def positive(uid,kind,expected):
        home()
        event=publish(uid,kind)
        wait_notice(event['event_id'],True)
        verify_priority(event['event_id'], {1:2,2:4,3:3,4:2,5:2}[kind])
        tap_notification(uid,kind,expected,event['message_id'],current_event_id=event['event_id'])
        wait_notice(event['event_id'],False)

    def dedup():
        event=publish(101,1)
        wait_notice(event['event_id'],True)
        independent_dedup(101,1,event)
        print('Actual manual dismissal, same-ID replay and fresh sentinel PASS',flush=True)

    def audit():
        event=publish(101,1)
        wait_notice(event['event_id'],True)
        security_audit()

    try:
        enroll()
        if foreground_failures:
            raise RuntimeError('Managed foreground service/notice prerequisite failed')
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        print('QA enrollment prerequisite FAIL: '+type(error).__name__,flush=True)
        return 3

    checks={'positive-channel':lambda:positive(101,1,'QA channel 101'),
            'positive-dm':lambda:positive(102,2,'QA DM 102'),
            'positive-group':lambda:positive(101,3,'QA group 101'),
            'positive-unicode':lambda:positive(102,4,'QA Unicode 102'),
            'positive-empty':lambda:positive(101,5,'QA empty 101'),
            'cold-activity':background_activity,'cold-process':cold_process,'dedup':dedup,
            'logout':logout_isolation,'recovery':cached_recovery,
            'permission':permission_cycle,'locked':locked_delivery,
            'no-cache':no_cache_recovery,'audit':audit}
    negative_cases={'absent':None,'wrong':'Failed to open notification',
        'wrong-account':'Failed to open notification','malformed':'Failed to open notification',
        'deleted':'QA neighbor channel','inaccessible':'Network request failed'}
    if args.suite.startswith('negative-'):
        case=args.suite.removeprefix('negative-')
        visible('Inbox',30)
        tap_negative(case,negative_cases[case])
    else:
        checks[args.suite]()
    if foreground_failures:
        raise RuntimeError('Managed foreground service/notice gates failed: '+', '.join(foreground_failures))
    return 0


if __name__=='__main__':
    try: sys.exit(main())
    except (QaBlocked, OSError, subprocess.SubprocessError) as error:
        print('QA case BLOCKED: '+type(error).__name__,flush=True)
        sys.exit(3)
