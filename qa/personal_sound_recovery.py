"""Actual cached recovery and cold delivery with only ntfy reachable.

Reuse the real synthetic publisher, live OS record and genuine SystemUI tap.
ADB reverse changes only the disposable loopback network, never app data.
"""
from contextlib import contextmanager
import re
import time

from personal_sound_routing import (APP, event_key, publish_personal, start_personal_case,
    single_tone_rule, open_rules)
from personal_sound_evidence import active_interception
from personal_sound_blocks import absent, guard_state

PORTS={18765,18766,18768}
ZULIP_PORTS=(18765,18768)
OFFLINE_COUNTERS=('logins','posts','post_attempts','registers','catalog_successes',
                  'navigation_serial','numeric_serial')


def reconnect(before,after,cursors):
    """Both requested live account streams reconnect on exact persisted events."""
    return all(after[k]==before[k] for k in ('logins','posts','post_attempts')) and all(
        after['active'][str(uid)]>=1 and after['subscriptions'][str(uid)]>before['subscriptions'][str(uid)]
        and after['last_since_event'][str(uid)]==event for uid,event in cursors.items())


def observe_route(ux,wait_until,event,owner,category,importance):
    key,actual=wait_until(lambda:event_key(ux.adb('shell','cmd','notification','list').splitlines(),event,owner),
                          'fresh exact recovered/negative Android event')
    wait_until(lambda:active_interception(ux.adb('shell','dumpsys','notification','--noredact'),
                                          key,category,importance) is False,
               'exact recovered/negative channel and importance, not intercepted')
    return actual


def force_stopped(ux):
    ux.adb('shell','am','force-stop',APP)
    if not re.search(r'\bstopped=true\b',ux.adb('shell','dumpsys','package',APP)):
        raise RuntimeError('Actual OS force-stopped package not observed')
    ux.wait_state(lambda s:s['active']=={'101':0,'102':0},'both streams closed after real force-stop',60)


def reopen(ux):
    ux.adb('shell','am','start','-W','-n',ux.activity)
    ux.node('Inbox',bottom=True,seconds=90)


def recovery_case(ux,wait_until):
    owners,deliver,_=start_personal_case(ux,wait_until)
    category,prefs=single_tone_rule(ux,wait_until,owners[102])
    rules={(owners[102],42):category}
    cursors={}
    for uid in (102,101):
        _,cursors[uid]=deliver(uid,'first-low',rules)
        guard_state(ux,prefs)
    before=ux.control('/stats')
    force_stopped(ux)
    queued={}
    seen=set(cursors.values())
    for uid in (102,101):
        _,queued[uid]=publish_personal(ux,uid,'first-low',seen)
        if ux.control('/stats')['active']!={'101':0,'102':0}:
            raise RuntimeError('Force-stopped streams unexpectedly active')
        absent(ux,queued[uid],owners[uid])
    for _ in range(3):
        for uid,event in queued.items(): absent(ux,event,owners[uid])
        time.sleep(1)
    guard_state(ux,prefs)
    reopen(ux)
    ux.wait_state(lambda s:reconnect(before,s,cursors),'both fresh receivers recover exact cached cursors',120)
    for uid in (102,101):
        observe_route(ux,wait_until,queued[uid],owners[uid],category if uid==102 else 'ntf-message-2',3 if uid==102 else 2)
        guard_state(ux,prefs)
    for uid in (102,101):
        deliver(uid,'first-low',rules)
        guard_state(ux,prefs)
    open_rules(ux,wait_until)
    ux.contains('Category available · '+category[-12:])
    guard_state(ux,prefs)
    print('Actual stored selected tone, stopped/cached delivery, exact cursors and peer restored',flush=True)


def reverse_ports(report):
    """Only unique exact local TCP mappings on the isolated device."""
    ports=set()
    for line in report.splitlines():
        if not line.strip():continue
        row=re.fullmatch(r'\S+ tcp:(\d+) tcp:(\d+)',line.strip())
        if not row or row[1]!=row[2] or int(row[1]) not in PORTS or int(row[1]) in ports:
            raise RuntimeError('Unexpected/duplicate device reverse mapping')
        ports.add(int(row[1]))
    return ports


def restore_zulip(adb):
    remaining=reverse_ports(adb('reverse','--list'))
    if 18766 not in remaining:
        raise RuntimeError('ntfy reverse mapping unexpectedly missing')
    for port in ZULIP_PORTS:
        if port not in remaining: adb('reverse',f'tcp:{port}',f'tcp:{port}')
    if reverse_ports(adb('reverse','--list'))!=PORTS:
        raise RuntimeError('Exact synthetic reverse mappings not restored')
    return remaining==PORTS


@contextmanager
def no_zulip(ux):
    if (ux.adb('shell','getprop','ro.kernel.qemu').strip()!='1' or
            ux.adb('shell','getprop','ro.build.version.sdk').strip()!='33' or
            reverse_ports(ux.adb('reverse','--list'))!=PORTS):
        raise RuntimeError('Exact disposable API33 loopback mapping not established')
    try:
        for port in ZULIP_PORTS: ux.adb('reverse','--remove',f'tcp:{port}')
        if reverse_ports(ux.adb('reverse','--list'))!={18766}:
            raise RuntimeError('Expected only ntfy reachable')
        yield
    finally:
        restore_zulip(ux.adb)


def exact_publication(ux,uid,path,params,message_id,seen):
    """Proof of one fresh wire event, including deliberately invalid metadata."""
    before=ux.control('/stats')['publishes']
    old=ux.adb('shell','cmd','notification','list').splitlines()
    result=ux.control(path,{'user':uid,**params})
    event=result.get('event_id','')
    if (result.get('sent')!=1 or result.get('failed',0)!=0 or result.get('message_id')!=message_id
            or (path=='/publish' and result.get('failed')!=0)
            or not re.fullmatch(r'QA[0-9]{10}',event) or event in seen or event_key(old,event) is not None
            or ux.control('/stats')['publishes']!={**before,str(uid):before[str(uid)]+1}):
        raise RuntimeError('Exact fresh synthetic publication not observed')
    seen.add(event)
    return event


def exact_personal_read(state,before_serial,anchor):
    """Authenticated fresh narrow read for this one selected fixture target."""
    if anchor!=10224:return False
    for row in state['numeric_reads']:
        if row['serial']<=before_serial or row['user']!=102 or row['anchor']!=anchor:continue
        terms=[(t.get('operator'),t.get('operand')) for t in row['narrow']]
        if terms in ([('channel',42),('topic','qa-sounds')],
                     [('stream',42),('topic','qa-sounds')],
                     [('topic','qa-sounds'),('channel',42)],
                     [('topic','qa-sounds'),('stream',42)]):
            return True
    return False


def cold_fallback_case(ux,wait_until,tap_selected):
    owners,deliver,_=start_personal_case(ux,wait_until)
    category,prefs=single_tone_rule(ux,wait_until,owners[102])
    rules={(owners[102],42):category}
    cursors={}
    for uid in (102,101):
        _,cursors[uid]=deliver(uid,'first-low',rules)
        guard_state(ux,prefs)
    before=ux.control('/stats')
    seen=set(cursors.values())
    # Remove both Zulip reverse ports, close the existing process and all TCP
    # connections, and start fresh from cache with only the real ntfy stream.
    with no_zulip(ux):
        force_stopped(ux)
        frozen=ux.control('/stats')
        # Native recovery must not depend on a loaded Flutter Inbox while
        # the authenticated Zulip service is unreachable.
        ux.adb('shell','am','start','-W','-n',ux.activity)
        ux.wait_state(lambda s:reconnect(before,s,cursors),'both cold cached subscriptions without Zulip',120)
        resolved=ux.adb('shell','cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.HOME')
        components=re.findall(r'(?m)^([a-zA-Z0-9_.]+)/[^\s]+$',resolved)
        if len(components)!=1 or components[0]==APP:
            raise RuntimeError('Actual HOME activity not resolved')
        ux.adb('shell','input','keyevent','KEYCODE_HOME')
        wait_until(lambda:(ux.focused_component() or '').startswith(components[0]+'/'),'actual launcher focused')
        def guard():
            guard_state(ux,prefs)
            stats=ux.control('/stats')
            if (reverse_ports(ux.adb('reverse','--list'))!={18766}
                    or any(stats[k]!=frozen[k] for k in OFFLINE_COUNTERS)
                    or not (ux.focused_component() or '').startswith(components[0]+'/')):
                raise RuntimeError('Cold/no-Zulip routing prerequisites changed')
        guard()
        for case in ('absent','wrong','malformed','cross-realm'):
            event=exact_publication(ux,102,'/negative',{'case':case},10299,seen)
            observe_route(ux,wait_until,event,owners[102],'ntf-message-4',4)
            guard()
        # Real bridge DM and group DM are unsupported by channel-first rules.
        for kind,priority in ((2,4),(3,3)):
            event=exact_publication(ux,102,'/publish',{'kind':kind},10200+kind,seen)
            observe_route(ux,wait_until,event,owners[102],f'ntf-message-{priority}',priority)
            guard()
        event=exact_publication(ux,102,'/personal-test-publish',{},None,seen)
        observe_route(ux,wait_until,event,owners[102],'ntf-message-3',3)
        guard()
        for uid,case in ((101,'first-low'),(102,'fallback-low'),(102,'first-high')):
            _,event=deliver(uid,case,rules)
            if event in seen: raise RuntimeError('Cold control event was not fresh')
            seen.add(event)
            guard()
        # Last event from the configured channel: actual native personal route
        # while cold-restored and offline, then genuine cold SystemUI tap after
        # restoration. No transfer of historical tap evidence.
        selected=event
    guard_state(ux,prefs)
    tap_selected(selected,10224,'QA personal 102 first-high','QA personal fixture 102 24')
    absent(ux,selected,owners[102])
    guard_state(ux,prefs)
    print('Cold cached selected and fallback routes without Zulip, real personal SystemUI tap/read observed',flush=True)
