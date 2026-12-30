"""One temporary predecessor-only Android 13 observation, not acceptance."""
import re
import time
from ux_device import APP, wait_until

SETTINGS='com.android.settings'

def intercept_observation(report,key,event):
    """Return exact active interception or unknown, plus old predicate metrics."""
    old=[r for r in re.split(r'(?m)^\s*NotificationRecord\(',report)[1:] if event in r and APP in r]
    old_pass=len(old)==1 and bool(re.search(r'\b(?:mIntercept|intercept|intercepted)=true\b',old[0]))
    unknown=(None,len(old),old_pass)
    sections=list(re.finditer(r'(?m)^  Notification List:[ \t]*$',report))
    if len(sections)!=1 or len(key.split('|'))<4 or key.split('|')[1]!=APP or event not in key.split('|')[3]:
        return unknown
    # API33 NotificationManagerService.dumpNotificationRecords uses four
    # spaces for live record headers and emits a two-space terminator.
    tail=report[sections[0].end()+1:]
    boundary=re.search(r'(?m)^(?: {0,2}\S| {0,2}$)',tail)
    if boundary is None: return unknown
    active=tail[:boundary.start()]
    rows=list(re.finditer(r'(?m)^    NotificationRecord\([^\n]*$',active))
    matches=[]
    for i,header in enumerate(rows):
        body=active[header.end():rows[i+1].start() if i+1<len(rows) else len(active)]
        keys=re.findall(r'(?m)^      key=([^\r\n]+)$',body)
        if key not in keys: continue
        if keys!=[key] or not re.search(r'\bpkg='+re.escape(APP)+r'\s',header[0]) or not re.search(r'\bimportance=3 key='+re.escape(key)+r': ',header[0]):
            return unknown
        fields=re.findall(r'(?m)^      mIntercept=([^\r\n]*)$',body)
        channels=re.findall(r"(?m)^      effectiveNotificationChannel=NotificationChannel\{mId='([^']+)'",body)
        if fields not in (['true'],['false']) or channels!=['ntf-message-3']: return unknown
        matches.append(fields[0]=='true')
    return (matches[0] if len(matches)==1 else None,len(old),old_pass)


def dnd_diagnostic(ux):
    ux.real_notice(3,3)
    before=ux.preferences()
    if not ux.granted() or ux.zen()!='0' or before['ntf-message-3'][1:3]!=(3,'false'):
        raise RuntimeError('DND diagnostic prerequisite missing')
    def observe(label,expected,*,compare_old=False):
        event=ux.real_notice(3,3)
        last=(None,0,False)
        key_count=0
        exact_samples=0
        total_samples=0
        old_pass_seen=False
        def read():
            nonlocal last,key_count,exact_samples,total_samples,old_pass_seen
            total_samples+=1
            keys=[key for key in ux.adb('shell','cmd','notification','list').splitlines()
                  if len(key.split('|'))>=4 and key.split('|')[1]==APP and event in key.split('|')[3]]
            key_count=len(keys)
            if key_count!=1:
                last=(None,0,False)
                return None
            last=intercept_observation(ux.adb('shell','dumpsys','notification','--noredact'),keys[0],event)
            old_pass_seen=old_pass_seen or last[2]
            if last[0] is not expected: return None
            exact_samples+=1
            return last
        try:
            if not compare_old:
                return wait_until(read,'exact fresh live p3 interception state '+label)
            # Reproduce the original 45-second observation window, not a
            # transient moment at delivery. An old PASS at any sample disproves
            # this reproduction; missing current state still fails closed.
            deadline=time.monotonic()+45
            while time.monotonic()<deadline:
                read()
                time.sleep(1)
            if exact_samples<2 or exact_samples!=total_samples or last[0] is not expected:
                raise RuntimeError('Exact fresh DND interception not sustained')
            return old_pass_seen
        finally:
            print('OSDIAG DND',label,'exact=',last[0], 'keys=',key_count,'exact_samples=',exact_samples,'total_samples=',total_samples,
                  'old_matches=',last[1], 'old_pass_seen=',old_pass_seen,flush=True)
    try:
        observe('normal',False)
        ux.adb('shell','cmd','notification','set_dnd','none')
        wait_until(lambda:ux.zen()=='2','actual total-silence DND enabled')
        old_pass_seen=observe('total-silence',True,compare_old=True)
    finally:
        ux.adb('shell','cmd','notification','set_dnd','off')
        wait_until(lambda:ux.zen()=='0','original DND restored')
        if ux.preferences()!=before or not ux.granted(): raise RuntimeError('DND changed channel or permission preferences')
    observe('restored',False)
    if ux.preferences()!=before or not ux.granted() or ux.zen()!='0': raise RuntimeError('DND final state changed')
    if old_pass_seen: raise RuntimeError('DND original observation failure not reproduced')
    print('OSDIAG DND: confirmed exact active interception versus old false negative',flush=True)


def sound_viewport(nodes,bounds):
    views=[bounds(n) for n in nodes if n.get('package')==SETTINGS
           and n.get('resource-id')==SETTINGS+':id/recycler_view'
           and n.get('scrollable')=='true' and bounds(n)]
    return views[0] if len(views)==1 else None


def sound_diagnostic(ux):
    ux.real_notice(3,3)
    before=ux.preferences()
    p3=before['ntf-message-3']
    if not ux.granted() or ux.zen()!='0' or p3[1:3]!=(3,'false') or p3[0] in ('null',"'null'"):
        raise RuntimeError('Sound diagnostic requires audible/default p3, permission, normal DND')
    ux.adb('shell','am','start','-W','-a','android.settings.CHANNEL_NOTIFICATION_SETTINGS',
           '--es','android.provider.extra.APP_PACKAGE',APP,'--es','android.provider.extra.CHANNEL_ID','ntf-message-3')
    reproduced=False
    def focus():
        component=ux.focused_component()
        return component and component.startswith(SETTINGS+'/')
    def find_sound():
        matches=ux.candidates('Sound',package=SETTINGS)
        return matches[0] if len(matches)==1 and matches[0].get('enabled')=='true' and focus() else None
    def open_sound():
        nonlocal reproduced
        try:
            ux.node('Sound',package=SETTINGS)
        except RuntimeError:
            reproduced=True
        if not reproduced:
            node=find_sound()
            if node is None: raise RuntimeError('Enabled unique Sound not observed')
            print('OSDIAG Sound already visible; original failure not reproduced',flush=True)
            ux.tap(node)
            return
        ux.default_category_switch()
        if ux.preferences()!=before or not focus(): raise RuntimeError('Sound category precondition changed')
        for attempt in range(1,4):
            nodes=ux.nodes()
            current=[n for n in nodes if n.get('package')==SETTINGS and ux.bounds(n)]
            matches=[n for n in current if 'Sound' in ux.label(n).splitlines()]
            view=sound_viewport(current,ux.bounds)
            print('OSDIAG Sound:',{'attempt':attempt,'sound_matches':len(matches),'viewport_confirmed':view is not None,
                'scrollable':sum(n.get('scrollable')=='true' for n in current),'focused_settings':bool(focus())},flush=True)
            if matches or view is None or not focus(): raise RuntimeError('Sound absent/viewport identity not established')
            a,b,c,d=view; x=str((a+c)//2)
            ux.adb('shell','input','swipe',x,str(b+3*(d-b)//4),x,str(b+(d-b)//4),'400')
            try:
                node=wait_until(find_sound,'enabled unique Sound after bounded scroll',8)
            except RuntimeError:
                continue
            if ux.preferences()!=before: raise RuntimeError('Sound preference changed before user action')
            ux.tap(node)
            print('OSDIAG Sound revealed after actual swipe',attempt,flush=True)
            return
        raise RuntimeError('Sound not revealed within three verified viewport gestures')
    ux.select_default_silence(open_sound=open_sound)
    if not reproduced: raise RuntimeError('Original Sound failure not reproduced')
    print('OSDIAG Sound: confirmed bounded scroll followed by native None/OK transition',flush=True)
