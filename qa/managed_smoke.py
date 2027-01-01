#!/usr/bin/env python3
"""Draft device-level managed enrollment and actual notification taps.

Uses the strict baseline QA UI primitives. No test-only application hooks.
"""
import argparse
import hashlib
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
from sequential_qa import EXECUTION_SUITES, INITIAL_CHOOSER_BLOCKED
from ux_device import DeviceUx, exact_notice_row, wait_until
from personal_sound_routing import personal_case_checks, personal_fixture_matches

CONTROL = 'http://127.0.0.1:18767'


class QaBlocked(RuntimeError):
    """An actual case prerequisite or test transport could not be established."""


class InitialChooserBlocked(QaBlocked):
    """The common initial two-account UI transition did not succeed."""


class NoticeTimeout(RuntimeError):
    """The expected absence/presence was not observed within the deadline."""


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
    bounds=valid_bounds(node)
    return (node.get('package') == 'io.github.abr797.pulse'
            and node.get('class') in {'android.view.View', 'android.widget.ImageView'}
            and label(node).splitlines()[-1:] == ['QA Managed']
            and bounds is not None and min(bounds) >= 0)


def realm_header(candidates, label):
    # Both pinned synthetic realms have the same QA Managed display name.
    # Do not choose an arbitrary match if a dump exposes duplicate headers.
    matches = [node for node in candidates if is_realm_header(node, label)]
    return matches[0] if len(matches) == 1 else None


def valid_bounds(node):
    bounds=[int(v) for v in re.findall(r'-?\d+',node.get('bounds',''))]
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


ROW_ID = 'com.android.systemui:id/expandableNotificationRow'


def matching_leaf_row(candidates,marker):
    matching=[n for n in candidates if n.get('package')=='com.android.systemui' and n.get('resource-id')==ROW_ID
              and notification_body(n,marker) is not None]
    # Compact Android group rows have a summary wrapping individual child
    # rows. The exact leaf, not the summary, is the intended notification.
    leaves=[n for n in matching if not any(other is not n and other in n.iter('node') for other in matching)]
    return leaves[0] if len(leaves)==1 else None


def contained(inner,outer):
    return outer[0]<=inner[0]<inner[2]<=outer[2] and outer[1]<=inner[1]<inner[3]<=outer[3]


def midpoint(bounds):
    return (bounds[0]+bounds[2])//2,(bounds[1]+bounds[3])//2


def parent_group(candidates,child):
    parents={n:p for p in candidates for n in p if n.tag=='node'}
    group=parents.get(child)
    while group is not None and group.get('resource-id')!=ROW_ID: group=parents.get(group)
    if group is None: return None,[],parents
    children=[n for n in group.iter('node') if n is not group and n.get('resource-id')==ROW_ID]
    buttons=[n for n in group.iter('node') if n.get('package')=='com.android.systemui'
             and n.get('resource-id') in {'android:id/expand_button','com.android.systemui:id/expand_button'}
             and not any(n in child_row.iter('node') for child_row in children)]
    return group,buttons,parents


def notice_geometry(candidates, marker, label, size):
    """Return only a fully visible, unambiguous actionable child row."""
    row=matching_leaf_row(candidates,marker)
    if row is None or row.get('clickable')!='true': return None
    # A compact child can advertise clickable even when its touch is intercepted
    # by the group summary. Require an observed expanded parent, not that flag.
    group,buttons,_=parent_group(candidates,row)
    if group is not None and (len(buttons)!=1 or buttons[0].get('content-desc','').strip()!='Collapse'):
        return None
    body=notification_body(row,marker)
    if body is None: return None
    outer=tuple(valid_bounds(row)); inner=tuple(valid_bounds(body))
    if not contained(outer,(0,0,*size)): return None
    x,y=midpoint(outer)[0],midpoint(inner)[1]
    for other in candidates:
        if other is row or other.get('package')!='com.android.systemui' or other.get('resource-id')!=ROW_ID:
            continue
        if row in other.iter('node') or other in row.iter('node'): continue
        bounds=valid_bounds(other)
        if bounds and max(outer[0],bounds[0])<min(outer[2],bounds[2]) and max(outer[1],bounds[1])<min(outer[3],bounds[3]):
            return None
    return outer,inner,(x,y)


def group_expand_geometry(candidates,marker,size):
    """Locate only the parent group header's visible Expand affordance."""
    child=matching_leaf_row(candidates,marker)
    if child is None: return None
    group,buttons,parents=parent_group(candidates,child)
    if group is None or len(buttons)!=1: return None
    outer=valid_bounds(group); inner=valid_bounds(child)
    if not outer or not inner or not contained(inner,outer) or not contained(outer,(0,0,*size)): return None
    children=[n for n in group.iter('node') if n is not group and n.get('resource-id')==ROW_ID]
    if len(children)<2: return None
    node=buttons[0]
    if node.get('content-desc','').strip()!='Expand': return None
    bounds=valid_bounds(node)
    if not bounds or not contained(bounds,outer): return None
    # #17 observed Android's header button extending 21 px into the first
    # compact child. Its center is in the actual header above every child;
    # reject an unsafe touch point, not the entire accessible hit rectangle.
    child_bounds=[valid_bounds(n) for n in children]
    if any(b is None or not contained(b,outer) for b in child_bounds): return None
    x,y=midpoint(bounds)
    if y+8>=min(b[1] for b in child_bounds): return None
    for other in candidates:
        if other is group or other.get('resource-id')!=ROW_ID or group in other.iter('node'): continue
        b=valid_bounds(other)
        if b and b[0]<=x<b[2] and b[1]<=y<b[3]: return None
    # ExpandButton or its header may own the click, not the text itself.
    action=node
    while action is not None and action is not group and action.get('clickable')!='true': action=parents.get(action)
    if action is None or action is group: return None
    return tuple(outer),tuple(inner),tuple(bounds),midpoint(bounds)


def clear_all_geometry(candidates,size):
    matches=[]
    for node in candidates:
        if node.get('package')!='com.android.systemui' or node.get('resource-id')!='com.android.systemui:id/dismiss_text' or node.get('clickable')!='true': continue
        if node.get('text','').strip()!='Clear all' and node.get('content-desc','').strip() not in {'Clear all','Clear all notifications'}: continue
        bounds=valid_bounds(node)
        if bounds and contained(bounds,(0,0,*size)): matches.append(tuple(bounds))
    return matches[0] if len(matches)==1 else None


def exact_package_uid(report):
    matches=re.findall(r'(?m)^package:io\.github\.abr797\.pulse uid:(\d+)\s*$',report)
    return int(matches[0]) if len(matches)==1 and int(matches[0])>=10000 else None


def exact_process_uid(report):
    match=re.search(r'(?m)^Uid:\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$',report)
    return int(match[1]) if match and len(set(match.groups()))==1 and int(match[1])>=10000 else None


def other_click_categories(before,after,key,active_categories):
    """Classify fresh other-key clicks without printing any key or payload."""
    result={'ntf-service':0,'ntf-message':0,'other-app-owned':0,'other-app':0}
    for line in (Counter(after.splitlines())-Counter(before.splitlines())).elements():
        if 'NotificationClicker' not in line or 'CLICK ' not in line or key in line:
            continue
        matched=[value for candidate,value in active_categories.items() if candidate in line]
        if len(matched)==1:
            category=matched[0]
        else:
            category='other-app-owned' if '|io.github.abr797.pulse|' in line else 'other-app'
        result[category]+=1
    return result


def active_notice_categories(report, keys):
    records=re.split(r'(?m)^\s*NotificationRecord\(',report)[1:]
    result={}
    for key in keys:
        if '|io.github.abr797.pulse|' not in key: continue
        categories=[]
        for record in records:
            if key not in record: continue
            if re.search(r'\bntf-service\b',record): categories.append('ntf-service')
            elif re.search(r'\bntf-message-[1-5]\b',record): categories.append('ntf-message')
        if len(set(categories))==1: result[key]=categories[0]
    return result


def file_presence(result):
    """Only a successful or clean false remote test establishes existence."""
    if result.returncode not in (0,1) or result.stdout or result.stderr:
        raise QaBlocked('File existence could not be established')
    return result.returncode==0


def ciphertext_bytes(result):
    """Never mistake cat error text or a partial read for ciphertext."""
    if result.returncode!=0 or result.stderr or len(result.stdout)<=28:
        raise QaBlocked('Encrypted file read not established')
    return result.stdout


def adb_failure_kind(error):
    output=error.output or ''
    if isinstance(output,bytes): output=output.decode(errors='replace')
    if re.search(r'permission denied|operation not permitted',output,re.I): return 'permission-denied'
    if re.search(r'not debuggable',output,re.I): return 'not-debuggable'
    if re.search(r'no such process',output,re.I): return 'process-missing'
    if re.search(r'unknown option|bad option|invalid argument|usage:',output,re.I): return 'command-unsupported'
    return 'unclassified'


def focused_window(report):
    """Report only the foreground window class, never raw window data."""
    match=re.search(r'(?m)^\s*mCurrentFocus=(.+)$',report)
    if not match: return 'unreported'
    value=match[1]
    if 'NotificationShade' in value or 'StatusBar' in value or 'com.android.systemui/' in value: return 'systemui'
    if 'io.github.abr797.pulse/' in value: return 'app'
    if 'launcher' in value.lower(): return 'launcher'
    if value.strip()=='null': return 'unreported'
    return 'other'


def other_click_counts(before,after,key):
    fresh=list((Counter(after.splitlines())-Counter(before.splitlines())).elements())
    clicks=[line for line in fresh if 'NotificationClicker' in line and 'CLICK ' in line and key not in line]
    return {'other_app_owned_clicks':sum('|io.github.abr797.pulse|' in line for line in clicks),
            'other_clicks':sum('|io.github.abr797.pulse|' not in line for line in clicks)}


def display_size(report):
    sizes=re.findall(r'(?m)^\s*(?:Physical|Override) size:\s*(\d+)x(\d+)\s*$',report)
    if not sizes: raise RuntimeError('Actual Android display size not observed')
    width,height=map(int,sizes[-1])
    if width<200 or height<200: raise RuntimeError('Invalid Android display size')
    return width,height


def verify_selection_interactions(before,after,key,expanded):
    """An Expand gesture may never silently replace the click baseline."""
    trace=interaction_delta(before,after,key)
    if expanded and ('NotifInteractionLog' not in before or not trace['buffer_observed']):
        raise QaBlocked('Group expansion interaction buffer unavailable')
    if trace['clicks'] or trace['stages'] or any(other_click_counts(before,after,key).values()):
        raise RuntimeError('Group expansion unexpectedly clicked a notification')


def pending_activity_state(report,event_id):
    records=re.split(r'(?m)^\s*(?:#\d+:\s*)?PendingIntentRecord\{',report)
    for record in records[1:]:
        if 'io.github.abr797.pulse' not in record or not re.search(r'/ntf/[0-9a-f]{64}/'+re.escape(event_id)+r'\b',record):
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
            and int(parts[0])>1 and parts[1]=='io.github.abr797.pulse']


def pending_intent_state(report,event_id):
    records=re.split(r'(?m)^\s*NotificationRecord\(',report)
    for record in records[1:]:
        if not re.search(r'ntf-message:[0-9a-f]{64}:'+re.escape(event_id)+r'\b',record) or 'io.github.abr797.pulse' not in record:
            continue
        match=re.search(r'\bcontentIntent\s*=\s*(\S+)',record)
        return 'unreported' if not match else 'absent' if match[1]=='null' else 'present' if match[1].startswith('PendingIntent') else 'unreported'
    return 'record_missing'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture',type=Path)
    parser.add_argument('baseline_script',type=Path)
    parser.add_argument('--serial',default='emulator-5560')
    parser.add_argument('--suite',required=True,choices=EXECUTION_SUITES)
    args=parser.parse_args()
    accounts=json.loads(args.fixture.read_text())['accounts']
    if not personal_fixture_matches(accounts,args.suite):
        parser.error('fixture variant must exactly match selected suite')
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
        url=wait_for(lambda n:n.get('package')=='io.github.abr797.pulse' and n.get('class')=='android.widget.EditText','managed realm URL')
        tap(url); adb('shell','input','text',account['realm'])
        tap(button('Continue'))
        field(0,'username',g['EMAIL']); field(1,'password',g['PASSWORD'])
        tap(button('Log in')); visible('Inbox',90)

    def chooser():
        tap(button('Menu'))
        deadline=time.monotonic()+60
        current=[]
        while time.monotonic()<deadline:
            current=g['nodes']()
            header=realm_header(current,label)
            if header is not None:
                print('Observed unique managed realm header:',header.get('class'),flush=True)
                tap(header)
                visible('Choose account')
                print('Observed actual account chooser after header tap',flush=True)
                return
            time.sleep(1)
        g['diagnose'](current)
        raise RuntimeError('Unique managed realm header not observed')

    def add_second_account():
        try:
            chooser()
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            raise InitialChooserBlocked('Initial account chooser not observed') from error
        login(accounts[1])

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
        return [key for key in keys if 'io.github.abr797.pulse' in key and event_id in key]

    def wait_notice(event_id, expected, timeout=40):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            count=len(notice_keys(event_id))
            if count > 1: raise RuntimeError('Duplicate active notification keys')
            if bool(count)==expected: return
            time.sleep(1)
        raise NoticeTimeout('Expected current Android notification state not observed')

    def verify_priority(event_id, priority):
        # The Android notification record must belong to this fresh event and
        # use the actual native priority-specific channel, not only raw JSON.
        report=adb('shell','dumpsys','notification','--noredact')
        records=re.split(r'(?m)^\s*NotificationRecord\(', report)
        expected_importance=min(priority,4)
        if not notice_keys(event_id) or not any(event_id in rec and 'io.github.abr797.pulse' in rec
                and f'ntf-message-{priority}' in rec
                and re.search(r'\b(?:mImportance|importance)\s*=\s*'+str(expected_importance)+r'\b', rec)
                for rec in records[1:]):
            raise RuntimeError('Native message priority channel/importance not observed')
        print(f'Observed Android event channel for priority {priority}',flush=True)

    def open_shade():
        # Let any heads-up notification and launcher transition finish before
        # expanding the shade. Command expansion does not send a click; all
        # message activation and dismissal below remain real touchscreen input.
        adb('shell','cmd','statusbar','collapse')
        time.sleep(6)
        adb('shell','cmd','statusbar','expand-notifications')
        time.sleep(1)

    def find_clickable_notice(marker,event_id):
        deadline=time.monotonic()+60
        candidates=[]; previous=None; previous_expand=None; reopened=False; expanded=False
        size=display_size(adb('shell','wm','size'))
        active=notice_keys(event_id)
        if len(active)!=1: raise QaBlocked('Exact notification key absent or ambiguous before selection')
        while time.monotonic()<deadline:
            focus=focused_window(adb('shell','dumpsys','window',timeout=15))
            candidates=g['nodes']()
            geometry=notice_geometry(candidates,marker,label,size) if focus=='systemui' else None
            if geometry is not None and geometry==previous:
                print(f'Stable SystemUI target: row={geometry[0]}, body={geometry[1]}, touch={geometry[2]}, display={size}',flush=True)
                return (*geometry,expanded)
            previous=geometry
            expand=group_expand_geometry(candidates,marker,size) if focus=='systemui' and geometry is None else None
            if expand is not None and expand==previous_expand and not expanded:
                if focused_window(adb('shell','dumpsys','window',timeout=15))!='systemui' or notice_keys(event_id)!=active:
                    raise QaBlocked('Group focus/target key changed before expansion')
                print(f'Observed compact child in group: summary={expand[0]}, child={expand[1]}, header Expand={expand[2]}',flush=True)
                adb('shell','input','tap',*map(str,expand[3]))
                expanded=True; previous=None; previous_expand=None
                time.sleep(1)
                if focused_window(adb('shell','dumpsys','window',timeout=15))!='systemui' or notice_keys(event_id)!=active:
                    raise QaBlocked('Group Expand gesture did not retain shade and target')
                continue
            previous_expand=expand
            if focus!='systemui' and not reopened and not expanded:
                adb('shell','cmd','statusbar','expand-notifications')
                reopened=True
            time.sleep(0.5)
        systemui=[n for n in candidates if n.get('package')=='com.android.systemui']
        matching=[n for n in systemui if marker in label(n)]
        rows=[(valid_bounds(n),n.get('clickable')) for n in systemui if n.get('resource-id')==ROW_ID]
        expansion=[(n.get('resource-id'),n.get('content-desc') if n.get('content-desc') in {'Expand','Collapse'} else 'other',n.get('clickable'),valid_bounds(n)) for n in systemui if n.get('resource-id','').endswith(':id/expand_button')]
        print(f'SystemUI selector diagnostic: focus={focus}, dump={g["last_dump_status"]}, nodes={len(systemui)}, marker_substring_nodes={len(matching)}, row_bounds_clickable={rows}, expand_buttons={expansion}, group_gesture={expanded}',flush=True)
        raise QaBlocked('Stable, unambiguous exact SystemUI notification target not observed')

    def interaction_log():
        # AOSP API33's exact interaction stages. Never emit raw keys or logs.
        try:
            return adb('shell','dumpsys','activity','service','com.android.systemui/.SystemUIService','NotifInteractionLog',timeout=15)
        except (OSError, subprocess.SubprocessError):
            return ''

    def home():
        report=adb('shell','cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.HOME')
        components=re.findall(r'(?m)^([a-zA-Z0-9_.]+)/[^\s]+$',report)
        if not components or components[-1]=='io.github.abr797.pulse': raise RuntimeError('Actual HOME activity not resolved')
        adb('shell','input','keyevent','KEYCODE_HOME')
        wait_for(lambda n:n.get('package')==components[-1],'resolved Android launcher foreground',30)

    def tap_actionable_notice(marker, expected, current_event_id, *, require_cold=False):
        before_serial=control('/stats')['numeric_serial']
        has_dispatch=lambda data: any(current_event_id in line and 'io.github.abr797.pulse' in line
            and ('new_intent' in line or 'create_activity' in line) for line in data.splitlines())
        try:
            for attempt in range(2):
                open_shade()
                record=adb('shell','dumpsys','notification','--noredact')
                content=pending_intent_state(record,current_event_id)
                print('Notification contentIntent state: '+content,flush=True)
                if content in ('record_missing','absent'): raise RuntimeError('Actionable notification has no active contentIntent')
                keys=notice_keys(current_event_id)
                if len(keys)!=1: raise RuntimeError('Exact active notification key not observed')
                before_interaction=interaction_log()
                before_pending=pending_activity_state(adb('shell','dumpsys','activity','intents'),current_event_id)
                print('Scoped PendingIntent before physical tap: '+str(before_pending),flush=True)
                try: before_dispatch=adb('logcat','-d','-b','events',timeout=15)
                except (OSError, subprocess.SubprocessError): before_dispatch=''
                categories=active_notice_categories(record,adb('shell','cmd','notification','list').splitlines())
                # Two successive non-overlapping row snapshots with shade focus
                # and a visible exact body are required before real input.
                _,_,point,expanded=find_clickable_notice(marker,current_event_id)
                # Expansion must not dispatch a notification. Keep the original
                # baseline through the final tap, including on diagnostic failure.
                verify_selection_interactions(before_interaction,interaction_log(),keys[0].strip(),expanded)
                if require_cold and exact_app_pids(adb('shell','ps','-A','-o','PID,NAME')):
                    raise RuntimeError('QA app process exists immediately before cold tap')
                if focused_window(adb('shell','dumpsys','window',timeout=15))!='systemui':
                    raise QaBlocked('Shade focus lost immediately before touch')
                if notice_keys(current_event_id)!=keys:
                    raise QaBlocked('Exact active notification key changed immediately before touch')
                x,y=map(str,point)
                # The same default touchscreen tap used by #15's successful
                # negative scenarios; no direct dispatch of the PendingIntent.
                adb('shell','input','tap',x,y)
                try:
                    wait_notice(current_event_id,False,timeout=12)
                    dispatched=True
                except NoticeTimeout:
                    dispatched=False
                try: after_dispatch=adb('logcat','-d','-b','events',timeout=15)
                except (OSError, subprocess.SubprocessError): after_dispatch=''
                after_pending=pending_activity_state(adb('shell','dumpsys','activity','intents'),current_event_id)
                after_interaction=interaction_log()
                trace=interaction_delta(before_interaction,after_interaction,keys[0].strip())
                alternatives=other_click_counts(before_interaction,after_interaction,keys[0].strip())
                print('Scoped SystemUI interaction: '+str(trace)+', other click counts='+str(alternatives)+', categories='+str(other_click_categories(before_interaction,after_interaction,keys[0].strip(),categories)),flush=True)
                print('After physical touch focus='+focused_window(adb('shell','dumpsys','window',timeout=15)),flush=True)
                correlated=has_dispatch(after_dispatch) and not has_dispatch(before_dispatch)
                reads=control('/stats')['numeric_serial']-before_serial
                print(f'Tap diagnostic attempt={attempt+1}: auto_cancel={dispatched}, activity_event_correlated={correlated}, fresh_numeric_reads={reads}, pending={after_pending}',flush=True)
                if dispatched:
                    if not trace['buffer_observed']: raise QaBlocked('Actual notification interaction buffer unavailable')
                    if trace['clicks']!=1 or any(alternatives.values()): raise RuntimeError('Exact notification click not established')
                    visible(expected,90)
                    break
                current=g['nodes']()
                print('After physical touch: SystemUI nodes='+str(sum(n.get('package')=='com.android.systemui' for n in current))+
                      ', app nodes='+str(sum(n.get('package')=='io.github.abr797.pulse' for n in current))+
                      ', clickable marker='+str(notification_target(current,marker,label) is not None),flush=True)
                # Never re-tap a notice after any evidence of real dispatch.
                if attempt or correlated or reads or any(alternatives.values()) or trace['clicks'] or trace['stages'] or after_pending['sent']=='true' or after_pending['canceled']=='true' or (before_pending['sent']!='record_missing' and after_pending['sent']=='record_missing') or len(notice_keys(current_event_id))!=1:
                    raise RuntimeError('Actual notification dispatch/auto-cancel not observed')
        finally:
            adb('shell','cmd','statusbar','collapse')

    def tap_notification(uid, kind, expected, message_id, *, fresh_read=True, current_event_id, require_cold=False):
        before_serial=control('/stats')['numeric_serial']
        tap_actionable_notice(f'QA bridge {uid} {kind}',expected,current_event_id,require_cold=require_cold)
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

    def permission_cycle(with_tap=True):
        # Explicitly exercise real Android permission state on the disposable device.
        # This is pm grant/revoke QA, not proof of the user-facing permission dialog.
        before=control('/stats')
        adb('shell','pm','revoke','io.github.abr797.pulse','android.permission.POST_NOTIFICATIONS')
        try:
            package_state=adb('shell','dumpsys','package','io.github.abr797.pulse')
            if not re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=false',package_state):
                raise RuntimeError('Real notification permission denial not observed')
            adb('shell','am','start','-W','-n',g['APP'])
            wait_state(lambda s:s['subscriptions']['101']>before['subscriptions']['101'] and s['active']['101']>=1,'receiver active after real permission revoke',120)
            package_state=adb('shell','dumpsys','package','io.github.abr797.pulse')
            if not re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=false',package_state):
                raise RuntimeError('Permission was no longer denied before publish')
            event=publish(101,1)
            for _ in range(8):
                if notice_keys(event['event_id']): raise RuntimeError('Notification displayed with denied permission')
                time.sleep(1)
            package_state=adb('shell','dumpsys','package','io.github.abr797.pulse')
            if not re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=false',package_state):
                raise RuntimeError('Permission denial not retained during publish')
        finally:
            adb('shell','pm','grant','io.github.abr797.pulse','android.permission.POST_NOTIFICATIONS')
        package_state=adb('shell','dumpsys','package','io.github.abr797.pulse')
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
        seed=publish(101,1)
        wait_notice(seed['event_id'],True) # delivery commits the exact event cursor first
        before=control('/stats')
        if control('/stream-control',{'user':101,'pause':True})!={'ok':True}:
            raise QaBlocked('No-cache stream pause not established')
        try:
            wait_state(lambda s:s['active']['101']==0,'no-cache account disconnected')
            dropped=publish(101,1,cache=False)
            if notice_keys(dropped['event_id']): raise RuntimeError('Uncached event delivered while disconnected')
        finally:
            if control('/stream-control',{'user':101,'pause':False})!={'ok':True}:
                raise QaBlocked('No-cache stream resume not established')
        try:
            wait_state(lambda s:s['active']['101']>=1 and s['subscriptions']['101']>before['subscriptions']['101']
                       and s['since_history']['101'][-1]=='event' and s['last_since_event']['101']==seed['event_id'],
                       'no-cache account reconnected using exact delivered event cursor',120)
        except RuntimeError:
            state=control('/stats')
            print('No-cache reconnect diagnostic: active='+str(state['active']['101'])+
                  ', new_subscriptions='+str(state['subscriptions']['101']-before['subscriptions']['101'])+
                  ', last_cursor_kind='+str(state['since_history']['101'][-1:])+
                  ', seed_cursor_matched='+str(state['last_since_event']['101']==seed['event_id']),flush=True)
            raise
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
        secrets=[*canaries['topics'],*canaries['endpoints'],*canaries['clicks'],*canaries['previews'],*canaries['credentials']]
        if not all(canaries[k] for k in ('topics','clicks','previews','credentials')):
            raise RuntimeError('Incomplete synthetic security audit canaries')
        if any(secret in log for secret in secrets):
            raise RuntimeError('Synthetic topic/endpoint/click/preview/credential in device logs')
        # The notification preview belongs in Android notification records, not in
        # its PendingIntent request data. Inspect intent records only, in memory.
        intents=adb('shell','dumpsys','activity','intents',timeout=25)
        if 'io.github.abr797.pulse' not in intents: raise RuntimeError('App PendingIntent records not observed for audit')
        if any(secret in intents for secret in secrets):
            raise RuntimeError('Synthetic topic/endpoint/click/preview/credential in PendingIntent records')
        print('Device log and PendingIntent exact synthetic capability/click/preview/credential canary scan: zero matches',flush=True)

    def independent_dedup(uid,kind,event):
        original=notice_keys(event['event_id']) if event is not None else []
        if len(original)!=1:
            raise RuntimeError('Original notification not retained for independent dismissal')
        try:
            # Clear all is a genuine user dismissal, independent of the grouped
            # message click boundary. This disposable isolated case has no other
            # message whose retention is under test.
            open_shade()
            size=display_size(adb('shell','wm','size'))
            previous=None; deadline=time.monotonic()+25
            while time.monotonic()<deadline:
                focus=focused_window(adb('shell','dumpsys','window',timeout=15))
                bounds=clear_all_geometry(g['nodes'](),size) if focus=='systemui' else None
                if bounds is not None and bounds==previous: break
                previous=bounds; time.sleep(0.5)
            else: bounds=None
            if bounds is not None:
                if focused_window(adb('shell','dumpsys','window',timeout=15))!='systemui' or notice_keys(event['event_id'])!=original:
                    raise QaBlocked('Exact target/focus changed before Clear all')
                print(f'Real SystemUI Clear all action bounds={bounds}',flush=True)
                adb('shell','input','tap',*map(str,midpoint(bounds)))
            else:
                # If the footer is not visible, use the actual individually
                # expanded message row and a real swipe instead.
                _,_,point,_=find_clickable_notice(f'QA bridge {uid} {kind}',event['event_id'])
                if focused_window(adb('shell','dumpsys','window',timeout=15))!='systemui' or notice_keys(event['event_id'])!=original:
                    raise QaBlocked('Exact target/focus changed before swipe')
                x,y=map(str,point)
                adb('shell','input','swipe',x,y,str(size[0]-2),y,'180')
            wait_notice(event['event_id'],False,timeout=20)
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

    def require_device_root(account_key):
        if re.fullmatch(r'[0-9a-f]{64}',account_key) is None: raise QaBlocked('Unexpected native tag scope')
        if adb('shell','getprop','ro.kernel.qemu').strip()!='1' or adb('shell','id','-u').strip()!='0':
            raise QaBlocked('Encrypted storage inspection requires already-rooted disposable emulator')
    def device_file_present(path):
        result=subprocess.run(['adb','-s',args.serial,'shell','test','-e',path],
                              capture_output=True,timeout=10)
        return file_presence(result)

    def account_file(account_key,directory,suffix=''):
        return '/data/user/0/io.github.abr797.pulse/no_backup/'+directory+'/'+account_key+suffix

    def encrypted_files(account_key,directories=('ntf','ntf-delivery')):
        require_device_root(account_key)
        records={}
        for directory in directories:
            path=account_file(account_key,directory)
            if not device_file_present(path): continue
            # exec-out can report transport success despite remote cat failure
            # and return error text. Use non-PTY shell v2 (remote exit status,
            # separate stderr) and an explicit existence check.
            raw=subprocess.run(['adb','-s',args.serial,'shell','-T','cat',path],
                               capture_output=True,timeout=10)
            if not device_file_present(path): continue
            records[directory]=ciphertext_bytes(raw)
        return records

    def files_absent(account_key,directories=('ntf','ntf-delivery'),suffixes=('','.bak','.new')):
        require_device_root(account_key)
        return all(not device_file_present(account_file(account_key,directory,suffix))
                   for directory in directories for suffix in suffixes)

    def logout_isolation(with_tap=True, *, personal=None):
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
        audit=control('/audit')
        initial={uid:encrypted_files(key) for uid,key in keys.items()}
        for records in initial.values():
            if set(records)!={'ntf','ntf-delivery'}: raise RuntimeError('Encrypted enrollment/checkpoint files not observed')
            if any(v.encode() in raw for raw in records.values() for v in [*audit['topics'],*audit['endpoints']]):
                raise RuntimeError('Plaintext synthetic capability in native account files')
        if personal is not None:
            from personal_sound_lifetime import removed_categories, lifetime_files_clean, scoped_active_keys, exit_home
            from personal_sound_blocks import absent, guard_state
            from personal_sound_routing import event_key, publish_personal, open_rules
            from personal_sound_recovery import observe_route
            if keys!=personal['owners']: raise RuntimeError('Personal lifetime scope changed before logout')
            before_prefs=personal['prefs']
            targets={personal['active'],personal['disabled']}
            guard_state(ux,before_prefs)
            for uid,category in ((101,personal['active']),(102,personal['peer'])):
                observe_route(ux,wait_until,personal['events'][uid],keys[uid],category,3)
            rule_files={uid:encrypted_files(key,('ntf-sounds',)).get('ntf-sounds') for uid,key in keys.items()}
            if not lifetime_files_clean(rule_files,[*audit['topics'],*audit['endpoints'],
                                                  *[a['realm'] for a in accounts],'qa-channel','qa-projects']):
                raise RuntimeError('Separate encrypted personal records not established')
            old_events={personal['events'][101],*personal['disabled_events']}
            seen=set(personal['events'].values())|personal['disabled_events']
            def check_personal_cleanup():
                guard_state(ux,deleted_prefs)
                if (not files_absent(keys[101],('ntf-sounds',))
                        or encrypted_files(keys[102],('ntf-sounds',))!={'ntf-sounds':rule_files[102]}):
                    raise RuntimeError('Old or peer personal rule storage changed after logout')
                for stale in old_events: absent(ux,stale,keys[101])
                if scoped_active_keys(adb('shell','cmd','notification','list').splitlines(),keys[101]):
                    raise RuntimeError('An old lifetime notification remains active')
                observe_route(ux,wait_until,personal['events'][102],keys[102],personal['peer'],3)
        chooser()
        row=wait_for(lambda n:accounts[0]['login']['email'] in label(n),'first synthetic account row')
        def center_y(n):
            a=[int(x) for x in re.findall(r'\d+',n.get('bounds',''))]
            return (a[1]+a[3])//2
        menus=[n for n in g['nodes']() if n.get('package')=='io.github.abr797.pulse' and label(n)=='Show menu' and n.get('clickable')=='true']
        if not menus: raise RuntimeError('Account menu not observed')
        menu=min(menus,key=lambda n:abs(center_y(n)-center_y(row)))
        if abs(center_y(menu)-center_y(row))>80: raise RuntimeError('Account menu not aligned to target row')
        tap(menu); tap(button('Log out')); visible('Log out?')
        if personal is not None:
            if control('/stats')['active']['101']<1:raise RuntimeError('No live old receiver during logout confirmation')
            # Fresh bridge publish on the still-active old stream while the
            # confirmation is visible; do not wait for display before logout.
            _,racing=publish_personal(ux,101,'first-low',seen)
            old_events.add(racing)
        tap(button('Log out'))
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
        if personal is not None:
            deleted_prefs=wait_until(lambda:current if removed_categories(before_prefs,current:=ux.preferences(),keys[101],targets) else None,
                                     'exact old active and disabled category cleanup, all peers unchanged',60)
            check_personal_cleanup()
            _,offline_personal=publish_personal(ux,101,'first-low',seen)
            old_events.add(offline_personal)
            check_personal_cleanup()
        offline=publish(101,2)
        other=publish(102,1)
        wait_notice(other['event_id'],True)
        if notice_keys(offline['event_id']): raise RuntimeError('Logged-out account received new event')
        if personal is not None: check_personal_cleanup()
        visible('Choose account'); before=control('/stats')['subscriptions']['101']; login(accounts[0])
        wait_state(lambda s:s['logins']['101']>=2 and s['active']['101']>=1 and s['posts']==s['post_attempts']=={'101':0,'102':1} and len(s['since_history']['101'])>before and s['since_history']['101'][before]=='none',
                   're-login uses history, new first subscription, no repeated enrollment DM',120)
        fresh=publish(101,1)
        wait_notice(fresh['event_id'],True)
        match=re.findall(r'ntf-message:([0-9a-f]{64}):'+fresh['event_id'],notice_keys(fresh['event_id'])[0])
        if len(match)!=1 or match[0] in keys.values() or set(encrypted_files(match[0]))!={'ntf','ntf-delivery'}:
            raise RuntimeError('Re-login did not create an isolated account lifetime')
        if notice_keys(outstanding[101]['event_id']) or notice_keys(offline['event_id']): raise RuntimeError('Logged-out notification reappeared')
        if personal is not None:
            new_owner=match[0]
            check_personal_cleanup()
            if not files_absent(new_owner,('ntf-sounds',)):
                raise RuntimeError('New lifetime unexpectedly has old personal rules')
            observe_route(ux,wait_until,fresh['event_id'],new_owner,'ntf-message-2',2)
            for uid,owner,case,category,importance in ((101,new_owner,'first-low','ntf-message-2',2),
                    (101,new_owner,'second-low','ntf-message-2',2),(102,keys[102],'first-low',personal['peer'],3)):
                _,new_event=publish_personal(ux,uid,case,seen)
                observe_route(ux,wait_until,new_event,owner,category,importance)
                check_personal_cleanup()
            if not files_absent(new_owner,('ntf-sounds',)):
                raise RuntimeError('Fresh delivery recreated personal rules')
        print('Real logout/re-login, account lifetime/ciphertext/checkpoint and other account isolation PASS',flush=True)
        if with_tap:
            tap_notification(101,1,'QA channel 101',fresh['message_id'],fresh_read=True,current_event_id=fresh['event_id'])
            wait_notice(fresh['event_id'],False)
            print('Actual notification tap after re-login PASS',flush=True)
        if personal is not None:
            exit_home(ux,wait_until)
            open_rules(ux,wait_until,uid=101)
            ux.node('No individual rules configured')
            check_personal_cleanup()
            print('Actual active/disabled old categories and storage removed; old/racing/offline notices absent, peer retained and new lifetime ordinary',flush=True)

    def enroll(*, first_only=False):
        adb('shell','am','start','-W','-n',g['APP'])
        # Fresh permission state: observe and grant through the actual OS dialog.
        permission=wait_for(lambda n:n.get('package') in {'com.android.permissioncontroller','com.google.android.permissioncontroller'}
            and n.get('resource-id','').endswith(':id/permission_allow_button') and n.get('clickable')=='true',
            'Android user-facing notification permission prompt',90)
        tap(permission)
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=true',adb('shell','dumpsys','package','io.github.abr797.pulse')): break
            time.sleep(1)
        else: raise RuntimeError('Android permission grant not observed after real prompt')
        visible('Choose account',90)
        login(accounts[0])
        wait_state(lambda s:s['logins']['101']>=1 and s['active']['101']>=1 and s['posts']['101']==s['post_attempts']['101']==0,
                   'first account uses real bot history without new DM')
        wait_foreground('one managed account')
        if first_only: return
        seeded=control('/seed-invalid-enrollment',{})['count']
        if seeded<20: raise RuntimeError('Negative enrollment fixture not seeded')
        add_second_account()
        wait_state(lambda s:s['logins']['102']>=1 and s['posts']['102']==s['post_attempts']['102']==1 and s['subscriptions']['102']==0 and s['active']['102']==0,
                   'invalid history rejected and one real request pending')
        for _ in range(7):
            state=control('/stats')
            if state['post_attempts']['102']!=1 or state['posts']['102']!=1 or state['subscriptions']['102']!=0 or state['active']['102']!=0:
                raise RuntimeError('Invalid enrollment history activated/repeated request')
            time.sleep(1)
        released=control('/release-enrollment',{})
        if not released['ok'] or released['count']!=seeded+4: raise RuntimeError('Exact bridge reply not released')
        wait_state(lambda s:s['logins']['102']>=1 and s['active']['102']>=1 and s['posts']['102']==s['post_attempts']['102']==1 and s['history_count']['102']==seeded+4,
                   'second account requests once and subscribes only after valid real bridge triple')
        wait_foreground('two managed accounts')

    def cached_recovery():
        # Reopen normally after force-stop; both stored enrollments must restore
        # without any repeated enrollment request. This is not a cold tap test.
        before=control('/stats')
        adb('shell','am','force-stop','io.github.abr797.pulse')
        stopped=adb('shell','dumpsys','package','io.github.abr797.pulse')
        if not re.search(r'\bstopped=true\b',stopped): raise RuntimeError('Force-stopped OS state not observed')
        wait_state(lambda s:s['active']=={'101':0,'102':0},'both streams closed after real force-stop',60)
        queued=publish(102,2)
        for _ in range(5):
            if notice_keys(queued['event_id']): raise RuntimeError('Notification received while force-stopped')
            time.sleep(1)
        adb('shell','am','start','-W','-n',g['APP'])
        wait_state(lambda s: all(s['subscriptions'][uid]>before['subscriptions'][uid] for uid in ('101','102'))
                   and s['posts']==s['post_attempts']=={'101':0,'102':1},'both subscriptions restore without enrollment DM',120)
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
        return any('io.github.abr797.pulse/' in line for line in activity.splitlines()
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
        cold_activity=launcher and not any('ActivityRecord{' in line and 'io.github.abr797.pulse/' in line
            for line in report.splitlines())
        if not cold_activity:
            raise QaBlocked('Actual launcher without live app ActivityRecord not observed')
        event=publish(101,3)
        wait_notice(event['event_id'],True)
        tap_notification(101,3,'QA group 101',event['message_id'],fresh_read=True,current_event_id=event['event_id'])
        wait_notice(event['event_id'],False)
        print('Real notification reopened app from background; launcher observed='+str(launcher)+'; cold Activity observed='+str(cold_activity),flush=True)

    def cold_process():
        if args.serial!='emulator-5560' or adb('shell','getprop','ro.build.version.sdk').strip()!='33':
            raise RuntimeError('Cold process probe requires the isolated API33 QA device')
        home()
        cold=publish(102,2)
        cold_tap_existing(cold['event_id'],lambda:tap_notification(102,2,'QA DM 102',cold['message_id'],
                          fresh_read=True,current_event_id=cold['event_id'],require_cold=True))

    def cold_tap_existing(event_id,tap_cold):
        # A real cold process tap requires a posted OS notice and no live app
        # process before tapping. Never force-stop: Android then removes notices
        # and disallows delivery until explicit launch. Only the disposable API33
        # emulator and exact app process are eligible for this probe.
        if args.serial!='emulator-5560' or adb('shell','getprop','ro.build.version.sdk').strip()!='33':
            raise RuntimeError('Cold process probe requires the isolated API33 QA device')
        def cold_observe(name, observe):
            try: return observe()
            except subprocess.CalledProcessError as error:
                print(f'Cold process ADB step={name} exit={error.returncode} reason={adb_failure_kind(error)}',flush=True)
                raise
            except subprocess.TimeoutExpired:
                print(f'Cold process ADB step={name} timed out',flush=True)
                raise
        def cold_step(name, *argv):
            return cold_observe(name,lambda:adb(*argv))
        cold_step('home','shell','input','keyevent','KEYCODE_HOME')
        cold_observe('observe-posted-notice',lambda:wait_notice(event_id,True))
        print('Cold process prerequisite: active target notice observed',flush=True)
        def app_pids():
            return exact_app_pids(cold_step('list-app-pid','shell','ps','-A','-o','PID,NAME'))
        pids=app_pids()
        if len(pids)!=1: raise QaBlocked('Expected exactly one QA app process before cold tap')
        print('Cold process prerequisite: one exact app PID',flush=True)
        # #16's exact run-as kill exited 1 without a classifiable reason.
        # Do not retry that known failing path. This runner already grants root
        # for disposable TLS provisioning. Use only a verified exact app PID,
        # package UID, /proc UID/name and emulator, with no force-stop.
        qemu=cold_step('verify-qemu','shell','getprop','ro.kernel.qemu').strip()=='1'
        rooted=cold_step('verify-root','shell','id','-u').strip()=='0'
        print(f'Cold process scope guards: qemu={qemu}, root={rooted}',flush=True)
        if not qemu or not rooted:
            raise QaBlocked('Cold process signal requires already-rooted disposable emulator')
        pid=str(pids[0])
        package_uid=exact_package_uid(cold_step('verify-package-uid','shell','cmd','package','list','packages','-U','io.github.abr797.pulse'))
        process_uid=exact_process_uid(cold_step('verify-process-uid','shell','cat','/proc/'+pid+'/status'))
        process_name=cold_step('verify-process-name','shell','cat','/proc/'+pid+'/cmdline').split('\x00',1)[0].strip()
        owned=package_uid is not None and process_uid==package_uid
        named=process_name=='io.github.abr797.pulse'
        unchanged=app_pids()==pids
        print(f'Cold process ownership guards: package_uid_observed={package_uid is not None}, uid_match={owned}, name_match={named}, pid_unchanged={unchanged}',flush=True)
        if not owned or not named or not unchanged:
            raise QaBlocked('Exact app package/process ownership changed before signal')
        print('Cold process prerequisite: already-rooted qemu, exact app PID and matching UID verified',flush=True)
        cold_step('root-exact-app-signal','shell','kill','-9',pid)
        print('Cold process signal command exit=0',flush=True)
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if not app_pids(): break
            time.sleep(1)
        else: raise RuntimeError('QA app process did not stop')
        print('Cold process prerequisite: app PID absent after signal',flush=True)
        if re.search(r'\bstopped=true\b',cold_step('verify-not-force-stopped','shell','dumpsys','package','io.github.abr797.pulse')):
            raise RuntimeError('Cold process test unexpectedly force-stopped the package')
        cold_observe('observe-retained-notice',lambda:wait_notice(event_id,True))
        print('Cold process prerequisite: target notice retained without force-stop',flush=True)
        if app_pids(): raise RuntimeError('QA app process restarted before genuine notification tap')
        cold_observe('real-cold-tap',tap_cold)
        cold_observe('observe-dismissed-notice',lambda:wait_notice(event_id,False))
        if not app_pids() or pids[0] in app_pids(): raise RuntimeError('New process not observed after real tap')
        wait_state(lambda s:s['active']['101']>=1 and s['active']['102']>=1 and s['posts']==s['post_attempts']=={'101':0,'102':1},
                   'both subscriptions restored after real cold process tap',120)
        print('Genuine OS notification opens cold app process and exact account/narrow/anchor PASS',flush=True)

    def tap_negative(case, expected):
        uid=102 # freshly enrolled, current synthetic account
        event=control('/negative',{'user':uid,'case':case})
        if not event['sent']: raise RuntimeError('Negative event publication failed')
        wait_notice(event['event_id'],True)
        before=control('/stats')['numeric_serial']
        marker=f'QA negative {case}'
        if case=='absent':
            open_shade()
            try:
                # The intentionally nonactionable notification must retain its
                # real exact body touch and no authenticated anchor read.
                node=wait_for(lambda n:n.get('package')=='com.android.systemui' and n.get('text')==marker,
                              'exact nonactionable negative notification body',45)
                focus=focused_window(adb('shell','dumpsys','window',timeout=15))
                print('Before negative physical touch: focus='+focus,flush=True)
                if focus!='systemui': raise QaBlocked('Shade focus lost before negative touch')
                tap(node)
            finally: adb('shell','cmd','statusbar','collapse')
        else:
            # Same proven real SystemUI row geometry, group expansion, scoped
            # interaction and auto-cancel as positive notifications.
            tap_actionable_notice(marker,expected,event['event_id'])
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
        if case in {'absent','wrong','wrong-account','cross-realm','malformed'}:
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

    def catalog_outage():
        enroll()
        before=control('/stats')
        if control('/catalog-availability',{'user':102,'pause':True})!={'ok':True}:
            raise QaBlocked('Catalog outage control not established')
        try:
            wait_state(lambda s:s['catalog_failures']['102']>before['catalog_failures']['102'],
                       'actual authenticated catalog/events failure',90)
            for _ in range(60):
                state=control('/stats')
                if state['post_attempts']!=before['post_attempts'] or min(state['active'].values())<1:
                    raise RuntimeError('Cached management lost on temporary catalog outage')
                time.sleep(1)
            for uid in (101,102):
                event=publish(uid,1); wait_notice(event['event_id'],True)
        finally:
            frozen=control('/stats')['catalog_successes']['102']
            control('/catalog-availability',{'user':102,'pause':False})
        wait_state(lambda s:s['catalog_successes']['102']>frozen
                   and s['post_attempts']==before['post_attempts'] and min(s['active'].values())>=1,
                   'authenticated catalog/event service restored without new DM',120)
        print('Actual catalog unavailability preserves cached managed subscriptions and delivery PASS',flush=True)

    def catalog_rejection(mode):
        enroll(first_only=True)
        if control('/catalog',{'mode':mode})!={'ok':True,'mode':mode}:
            raise RuntimeError('Catalog fixture setup not observed')
        add_second_account()
        wait_state(lambda s:s['logins']['102']>=1 and s['registers']['102']>=1,
                   'second account authenticated and actual directory returned',60)
        # Wait across the bounded initial and slow policy-refresh periods.
        for _ in range(75):
            state=control('/stats')
            if state['post_attempts']['102'] or state['posts']['102'] or state['subscriptions']['102'] or state['active']['102']:
                raise RuntimeError('Unsafe enrollment in non-unique or untrusted catalog')
            if state['active']['101']<1: raise RuntimeError('Other managed account lost subscription')
            time.sleep(1)
        stale=publish(102,1)
        other=publish(101,1)
        wait_notice(other['event_id'],True)
        for _ in range(10):
            state=control('/stats')
            if notice_keys(stale['event_id']) or state['post_attempts']['102'] or state['subscriptions']['102']:
                raise RuntimeError('Unmanaged account received NTF notice or attempted enrollment')
            time.sleep(1)
        print('Actual login and catalog rejection '+mode+' PASS',flush=True)

    def catalog_replacement():
        enroll()
        old=publish(102,1); sentinel=publish(101,1)
        wait_notice(old['event_id'],True); wait_notice(sentinel['event_id'],True)
        tags=notice_keys(old['event_id'])
        if len(tags)!=1: raise RuntimeError('Exact pre-revocation notification not observed')
        matches=re.findall(r'ntf-message:([0-9a-f]{64}):'+old['event_id'],tags[0])
        if len(matches)!=1: raise RuntimeError('Exact pre-revocation scope not observed')
        account_key=matches[0]
        prior=encrypted_files(account_key)
        if set(prior)!={'ntf','ntf-delivery'}: raise RuntimeError('Pre-revocation encrypted files not observed')
        before=control('/stats')
        if control('/catalog',{'mode':'replacement'})!={'ok':True,'mode':'replacement'}:
            raise RuntimeError('Authenticated catalog replacement not configured')
        wait_state(lambda s:s['catalog_event_count']['102']==2 and s['catalog_ack']['102']>=s['catalog_last']['102'] and s['active']['102']==0 and s['active']['101']>=1,
                   'old bot revoked and other realm unaffected',150)
        wait_notice(old['event_id'],False)
        wait_notice(sentinel['event_id'],True)
        deadline=time.monotonic()+45
        previous=None
        while time.monotonic()<deadline:
            updated=encrypted_files(account_key)
            changed='ntf' in updated and updated['ntf']!=prior['ntf']
            delivery_absent=files_absent(account_key,('ntf-delivery',))
            enrollment_artifacts_absent=files_absent(account_key,('ntf',),('.bak','.new'))
            status=(set(updated),changed,delivery_absent,enrollment_artifacts_absent)
            if status!=previous:
                print('Revocation storage diagnostic: enrollment_present='+str('ntf' in updated)+
                      ', enrollment_ciphertext_changed='+str(changed)+
                      ', delivery_ciphertext_present='+str('ntf-delivery' in updated)+
                      ', delivery_files_absent='+str(delivery_absent)+
                      ', enrollment_atomic_artifacts_absent='+str(enrollment_artifacts_absent),flush=True)
                previous=status
            if set(updated)=={'ntf'} and changed and delivery_absent and enrollment_artifacts_absent: break
            time.sleep(1)
        else: raise RuntimeError('Durable invalidation/checkpoint removal not observed')
        for _ in range(75):
            state=control('/stats')
            if state['post_attempts']['102']!=before['post_attempts']['102'] or state['posts']['102']!=before['posts']['102'] or state['active']['102'] or state['subscriptions']['102']!=before['subscriptions']['102']:
                raise RuntimeError('Replacement bot accepted for same lifetime')
            time.sleep(1)
        stale=publish(102,1); other=publish(101,1)
        wait_notice(other['event_id'],True)
        for _ in range(10):
            state=control('/stats')
            if notice_keys(stale['event_id']) or state['active']['102'] or state['post_attempts']['102']!=before['post_attempts']['102']:
                raise RuntimeError('Revoked account received stale NTF notice or attempted enrollment')
            time.sleep(1)
        print('Actual catalog replacement revoked prior subscription without replacement DM PASS',flush=True)

    def cold_fcm():
        # Synthetic transport boundary ONLY: explicit root broadcast to the
        # exact release APK's real permission-protected FlutterFire receiver.
        # No production FCM, no injected application code or debug APK.
        if args.serial!='emulator-5560' or adb('shell','getprop','ro.kernel.qemu').strip()!='1' or adb('shell','id','-u').strip()!='0':
            raise QaBlocked('FCM receiver probe requires already-rooted disposable emulator')
        if control('/legacy-fcm-fixture',{})!={'ok':True,'feature':467}:
            raise QaBlocked('Expected legacy FCM fixture mode not applied')
        enroll(first_only=True)
        if control('/catalog',{'mode':'absent'})!={'ok':True,'mode':'absent'}:
            raise QaBlocked('Ordinary account fixture not configured')
        add_second_account()
        wait_state(lambda s:s['logins']['102']>=1 and s['registers']['102']>=1
                   and s['active']['101']>=1 and s['post_attempts']=={'101':0,'102':0}
                   and s['subscriptions']['102']==0,'managed and ordinary account established',90)
        component='io.github.abr797.pulse/io.flutter.plugins.firebase.messaging.FlutterFirebaseMessagingReceiver'
        receivers=adb('shell','cmd','package','query-receivers','--brief','-a','com.google.android.c2dm.intent.RECEIVE',
                      '-p','io.github.abr797.pulse')
        if component not in receivers:
            raise QaBlocked('Actual signed APK Firebase receiver not resolved')
        def pids():
            return exact_app_pids(adb('shell','ps','-A','-o','PID,NAME'))
        def stop():
            home()
            initial=pids()
            if len(initial)!=1: raise QaBlocked('Exact app process not observed for cold FCM')
            pid=str(initial[0])
            uid=exact_package_uid(adb('shell','cmd','package','list','packages','-U','io.github.abr797.pulse'))
            if uid is None or uid!=exact_process_uid(adb('shell','cat','/proc/'+pid+'/status')) \
                or adb('shell','cat','/proc/'+pid+'/cmdline').split('\x00',1)[0].strip()!='io.github.abr797.pulse' or pids()!=initial:
                raise QaBlocked('Cold FCM process identity changed')
            adb('shell','kill','-9',pid)
            deadline=time.monotonic()+15
            while time.monotonic()<deadline and pids(): time.sleep(0.5)
            if pids() or foreground_app() or re.search(r'\bstopped=true\b',adb('shell','dumpsys','package','io.github.abr797.pulse')):
                raise QaBlocked('No actual non-force-stopped cold FCM process boundary')
            return initial[0]
        def background_log(pid):
            return adb('logcat','-d','--pid='+str(pid),'-s','FLTFireMsgReceiver:D','FLTFireMsgService:I')
        def inject(uid,marker,number,*,cold_pid=None):
            realm=next(a['realm'] for a in accounts if a['login']['user_id']==uid)
            fields={'google.message_id':marker,'google.original_priority':'high','google.delivered_priority':'high',
                    'from':'123456789','event':'message','server':'qa.invalid','realm_id':'4','realm_uri':realm,
                    'user_id':str(uid),'realm_name':'QAManaged','zulip_message_id':str(number),'time':str(int(time.time())),
                    'content':marker,'sender_id':'103','sender_avatar_url':realm+'/static/icon.png',
                    'sender_full_name':'QASender','recipient_type':'stream','stream_id':'42','stream':'qa-channel','topic':marker}
            prior=pids()
            if cold_pid is not None and prior: raise QaBlocked('App restarted before cold broadcast')
            if cold_pid is None and len(prior)!=1: raise QaBlocked('Expected live background process')
            prior_count=background_log(prior[0]).count('broadcast received for message') if prior else 0
            argv=['shell','am','broadcast','-a','com.google.android.c2dm.intent.RECEIVE','-n',component]
            for key,val in fields.items(): argv.extend(['--es',key,val])
            response=adb(*argv,timeout=30)
            if 'Broadcast completed' not in response: raise QaBlocked('Synthetic Firebase broadcast not completed')
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                live=pids()
                if len(live)==1 and (cold_pid is None or live[0]!=cold_pid) and not foreground_app():
                    if prior and live!=prior: raise QaBlocked('Background process changed during warm positive control')
                    log=background_log(live[0])
                    if log.count('broadcast received for message')>prior_count and 'FlutterFirebaseMessagingBackgroundService started!' in log:
                        return live[0]
                time.sleep(1)
            raise QaBlocked('Real FlutterFire receiver/background service execution not observed')
        old=stop()
        pid=inject(101,'qa-fcm-managed-cold',59001,cold_pid=old)
        inject(102,'qa-fcm-ordinary-warm',59002)
        wait_notice('qa-fcm-ordinary-warm',True,60)
        if pids()!=[pid] or foreground_app():
            raise QaBlocked('Cold FCM positive control not in same background process')
        inject(101,'qa-fcm-managed-warm',59003)
        for _ in range(15):
            if notice_keys('qa-fcm-managed-cold') or notice_keys('qa-fcm-managed-warm'):
                raise RuntimeError('Managed account received actual synthetic legacy FCM notification')
            time.sleep(1)
        # The ordinary positive control itself must also work from cold.
        old=stop()
        inject(102,'qa-fcm-ordinary-cold',59004,cold_pid=old)
        wait_notice('qa-fcm-ordinary-cold',True,60)
        if foreground_app() or control('/stats')['post_attempts']!={'101':0,'102':0}:
            raise RuntimeError('Unexpected UI/DM during actual cold background receiver')
        print('Actual signed-release cold FlutterFire background receiver, durable managed suppression and ordinary positive control PASS; synthetic FCM transport, live external FCM NOT RUN',flush=True)

    def reinstall():
        # The isolated runner installed the verified published predecessor.
        # Prove a true upgrade, without clearing either enrolled account.
        run=args.fixture.parent
        apk=run/'zulip/build/app/outputs/flutter-apk/app-release.apk'
        expected=(run/'configured-apk.sha256').read_text().strip()
        with apk.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=expected:
                raise QaBlocked('Reinstall APK digest mismatch')
        def installed_version():
            values=set(re.findall(r'(?m)^\s*versionCode=(\d+)\b',
                adb('shell','dumpsys','package','io.github.abr797.pulse')))
            if len(values)!=1:
                raise QaBlocked('Unambiguous installed pulse version unavailable')
            return int(values.pop())
        if installed_version()!=275:
            raise QaBlocked('Published predecessor version not observed')
        before=control('/stats')
        if 'package:com.zulipmobile' not in adb('shell','pm','list','packages','com.zulipmobile').splitlines():
            raise QaBlocked('Pinned official app not installed')
        handlers=adb('shell','cmd','package','query-activities','--brief','-a','android.intent.action.VIEW',
                     '-c','android.intent.category.BROWSABLE','-d','zulip://login')
        if 'com.zulipmobile/' not in handlers or 'io.github.abr797.pulse/' not in handlers:
            raise RuntimeError('Expected separate official and pulse login link handlers not observed')
        adb('shell','am','start','-W','-a','android.intent.action.VIEW','-c','android.intent.category.BROWSABLE','-d','zulip://login')
        resolver_packages={'android','com.android.intentresolver'}
        resolver=wait_for(lambda n:n.get('package') in resolver_packages and label(n).casefold()=='pulse',
                          'real Android login-link resolver pulse choice',30)
        if not any(n.get('package') in resolver_packages and label(n).casefold()=='zulip' for n in g['nodes']()):
            raise RuntimeError('Official app choice not present in real link resolver')
        tap(resolver)
        deadline=time.monotonic()+30
        clicked_once=False
        while time.monotonic()<deadline and not foreground_app():
            once=[n for n in g['nodes']() if n.get('package') in resolver_packages and label(n).casefold()=='just once']
            if len(once)==1 and not clicked_once:
                tap(once[0]); clicked_once=True
            time.sleep(1)
        if not foreground_app(): raise RuntimeError('Actual synthetic login link did not resolve to pulse')
        print('Actual shared Android login-link chooser and pulse selection observed (no login credential or live SSO)',flush=True)
        ux_upgrade=DeviceUx(g,control,chooser,accounts,wait_state,verify_priority,pending_intent_state)
        ux_upgrade.real_notice(3,3)
        adb('shell','am','start','-W','-a','android.settings.CHANNEL_NOTIFICATION_SETTINGS',
            '--es','android.provider.extra.APP_PACKAGE','io.github.abr797.pulse',
            '--es','android.provider.extra.CHANNEL_ID','ntf-message-3')
        saved_preferences=ux_upgrade.select_default_silence()
        adb('shell','am','start','-W','-n',g['APP'])
        if 'Success' not in adb('install','-r',str(apk),timeout=120):
            raise RuntimeError('Actual same-signer upgrade not accepted')
        installed=adb('shell','pm','path','io.github.abr797.pulse').strip()
        if not installed.startswith('package:') or '\n' in installed or adb('shell','sha256sum',installed.removeprefix('package:')).split()[0]!=expected:
            raise RuntimeError('Installed upgrade bytes do not match exact candidate')
        if installed_version()!=276:
            raise RuntimeError('Candidate version not observed after upgrade')
        adb('shell','am','start','-W','-n',g['APP'])
        visible('Inbox',90)
        wait_state(lambda s:all(s['subscriptions'][str(uid)]>before['subscriptions'][str(uid)]
                       and s['active'][str(uid)]>=1 for uid in (101,102))
                   and s['logins']==before['logins'] and s['post_attempts']==before['post_attempts'],
                   'both subscriptions restored without new login/DM after same-signer upgrade',120)
        if 'package:com.zulipmobile' not in adb('shell','pm','list','packages','com.zulipmobile').splitlines():
            raise RuntimeError('Official app lost during pulse reinstall')
        if ux_upgrade.preferences()!=saved_preferences or not ux_upgrade.granted() or ux_upgrade.zen()!='0':
            raise RuntimeError('Predecessor user-selected OS sound preference not preserved after upgrade')
        ux_upgrade.real_notice(3,3)
        for uid in (101,102):
            event=publish(uid,1); wait_notice(event['event_id'],True)
        wait_foreground('upgraded candidate')
        def service_shade(expected_text):
            adb('shell','cmd','statusbar','expand-notifications')
            try:
                deadline=time.monotonic()+60
                while time.monotonic()<deadline:
                    if exact_notice_row(g['nodes'](),'pulse notification service',expected_text) is not None:
                        return
                    time.sleep(1)
                raise RuntimeError('Expected actual foreground title/connection text not observed')
            finally:
                adb('shell','cmd','statusbar','collapse')
        service_shade('Connected')
        try:
            for uid in (101,102):
                if control('/stream-control',{'user':uid,'pause':True})!={'ok':True}:
                    raise QaBlocked('Controlled stream suspension unavailable')
            wait_state(lambda s:max(s['active'].values())==0,'both synthetic streams closed',60)
            service_shade('Connecting or waiting for network')
        finally:
            for uid in (101,102):
                if control('/stream-control',{'user':uid,'pause':False})!={'ok':True}:
                    raise QaBlocked('Controlled stream restoration unavailable')
        wait_state(lambda s:min(s['active'].values())>=1,'both synthetic streams restored',120)
        service_shade('Connected')
        print('Actual candidate foreground brand and connected/waiting/recovered text observed',flush=True)
        print('Actual co-installation, same-signer upgrade 275 -> 276 and account retention PASS',flush=True)

    if args.suite=='cold-fcm':
        cold_fcm()
        if foreground_failures: raise RuntimeError('Foreground prerequisite failed')
        return 0
    if args.suite.startswith('catalog-'):
        mode=args.suite.removeprefix('catalog-')
        if mode=='replacement': catalog_replacement()
        elif mode=='outage': catalog_outage()
        else: catalog_rejection(mode)
        expected={'101':0,'102':1 if mode in {'replacement','outage'} else 0}
        if control('/stats')['post_attempts']!=expected:
            raise RuntimeError('Unexpected enrollment POST attempt in catalog scenario')
        if foreground_failures: raise RuntimeError('Foreground prerequisite failed')
        return 0

    try:
        enroll()
        if foreground_failures:
            raise RuntimeError('Managed foreground service/notice prerequisite failed')
    except InitialChooserBlocked:
        raise
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        print('QA enrollment prerequisite FAIL: '+type(error).__name__,flush=True)
        return 3

    ux=DeviceUx(g,control,chooser,accounts,wait_state,verify_priority,pending_intent_state) if args.suite.startswith('ux-') else None
    def observe_personal_notice(marker,event,title):
        open_shade()
        try:
            find_clickable_notice(marker,event)
            if exact_notice_row(g['nodes'](),title,'**QA Sender:** '+marker) is None:
                raise RuntimeError('Exact personal SystemUI title/body not observed')
        finally:
            adb('shell','cmd','statusbar','collapse')
    def tap_personal_selected(event_id,anchor,marker,body):
        def tap_cold():
            # Callback runs after verified old process absence. Do not count
            # an authenticated pre-kill read from the restored connection.
            before_serial=control('/stats')['numeric_serial']
            tap_actionable_notice(marker,body,event_id,require_cold=True)
            from personal_sound_recovery import exact_personal_read
            wait_state(lambda s:exact_personal_read(s,before_serial,anchor),
                       'fresh authenticated personal account/channel/topic/anchor',25)
        cold_tap_existing(event_id,tap_cold)

    checks={**personal_case_checks(ux,wait_until,observe_personal_notice,tap_selected=tap_personal_selected,logout=logout_isolation), 'ux-navigation':lambda:ux.navigation(),'ux-dm-pins':lambda:ux.dm_pins(logout_isolation),
            'ux-message-actions':lambda:ux.message_actions(),
            'ux-notifications-status':lambda:ux.notification_status(),
            'ux-notifications-local-test':lambda:ux.notification_local_test(),
            'ux-notifications-clipboard':lambda:ux.notification_clipboard(),
            'ux-notifications-category':lambda:ux.notification_category(),
            'ux-notifications-denied-permission':lambda:ux.notification_denied_permission(),
            'positive-channel':lambda:positive(101,1,'QA channel 101'),
            'positive-dm':lambda:positive(102,2,'QA DM 102'),
            'positive-group':lambda:positive(101,3,'QA group 101'),
            'positive-unicode':lambda:positive(102,4,'QA Unicode 102'),
            'positive-empty':lambda:positive(101,5,'QA empty 101'),
            'cold-activity':background_activity,'cold-process':cold_process,'dedup':dedup,
            'logout':logout_isolation,'recovery':cached_recovery,
            'permission':permission_cycle,'locked':locked_delivery,
            'no-cache':no_cache_recovery,'audit':audit,'reinstall':reinstall}
    negative_cases={'absent':None,'wrong':'Failed to open notification',
        'wrong-account':'Failed to open notification','cross-realm':'Failed to open notification','malformed':'Failed to open notification',
        'deleted':'QA neighbor channel','inaccessible':'Network request failed'}
    if args.suite.startswith('negative-'):
        case=args.suite.removeprefix('negative-')
        visible('Inbox',30)
        tap_negative(case,negative_cases[case])
    else:
        checks[args.suite]()
    if control('/stats')['post_attempts']!={'101':0,'102':1}:
        raise RuntimeError('Unexpected enrollment POST attempt during scenario')
    if foreground_failures:
        raise RuntimeError('Managed foreground service/notice gates failed: '+', '.join(foreground_failures))
    return 0


if __name__=='__main__':
    try: sys.exit(main())
    except InitialChooserBlocked:
        print('QA common initial account chooser BLOCKED',flush=True)
        sys.exit(INITIAL_CHOOSER_BLOCKED)
    except (QaBlocked, OSError, subprocess.SubprocessError) as error:
        print('QA case BLOCKED: '+type(error).__name__,flush=True)
        sys.exit(3)
