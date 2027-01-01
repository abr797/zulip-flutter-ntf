"""Exercise real Android Settings intent fallback/failure on disposable API33.

Only two pinned OS activity components are disabled via PackageManager; no
writes to app rules, categories or tones. The outer runner separately verifies
and restores the original component state even after a child timeout.
"""
import re
import shlex

from personal_sound_routing import (APP, SETTINGS, _focus, _scroll_action, local_effects_unchanged,
    return_rule, single_tone_rule, start_personal_case)
from personal_sound_blocks import guard_state

CHANNEL_ACTION='android.settings.CHANNEL_NOTIFICATION_SETTINGS'
APP_ACTION='android.settings.APP_NOTIFICATION_SETTINGS'
# android-13.0.0_r1 Settings AndroidManifest.xml exported DEFAULT activities.
CHANNEL_COMPONENT=SETTINGS+'/.notification.app.ChannelPanelActivity'
APP_COMPONENT=SETTINGS+'/.Settings$AppNotificationSettingsActivity'
TARGETS={CHANNEL_COMPONENT:CHANNEL_ACTION,APP_COMPONENT:APP_ACTION}
FALLBACK_STATUS='Find the category by its code in Android app notification settings.'
FAILED_STATUS='Could not configure category.'
SUCCESS_STATUS='Requested Android settings. Sound selection has not been verified.'


def class_name(component):
    return SETTINGS+component.split('/')[1]


def component_overrides(adb):
    report=adb('shell','dumpsys','package',SETTINGS)
    lines=report.splitlines()
    headers=[i for i,line in enumerate(lines) if re.fullmatch(r'\s*User 0:.*\binstalled=true\b.*\benabled=0(?:\s.*)?',line)]
    if len(headers)!=1:raise RuntimeError('Expected unique default-enabled Settings package for isolated user 0')
    start=headers[0]; indent=len(lines[start])-len(lines[start].lstrip())
    sections={}
    for i in range(start+1,len(lines)):
        line=lines[i]
        if line.strip() and len(line)-len(line.lstrip())<=indent:break
        if line.strip() not in ('enabledComponents:','disabledComponents:'):continue
        name=line.strip()[:-1]
        if name in sections:raise RuntimeError('Duplicate Settings override section')
        level=len(line)-len(line.lstrip())
        values=[]
        for entry in lines[i+1:]:
            if not entry.strip() or len(entry)-len(entry.lstrip())<=level:break
            if not re.fullmatch(r'[\w.$]+',entry.strip()):raise RuntimeError('Malformed Settings component override')
            values.append(entry.strip())
        if not values or len(set(values))!=len(values):raise RuntimeError('Invalid Settings component override list')
        sections[name]=frozenset(values)
    enabled=sections.get('enabledComponents',frozenset())
    disabled=sections.get('disabledComponents',frozenset())
    if enabled & disabled:raise RuntimeError('Conflicting Settings overrides')
    return enabled,disabled


def check_resolvers(adb,disabled):
    for component,action in TARGETS.items():
        args=('--components','--query-flags','65536','--user','0','-a',action)
        candidates=adb('shell','cmd','package','query-activities',*args).strip()
        resolved=adb('shell','cmd','package','resolve-activity',*args).strip()
        if component in disabled:
            if candidates!='No activities found' or resolved!='No activity found':
                raise RuntimeError('Disabled Settings action still resolves')
        elif candidates!=component or resolved!=component:
            raise RuntimeError('Expected one exact pinned Settings activity')


def settings_baseline(adb):
    if (adb('shell','getprop','ro.build.version.sdk').strip()!='33' or adb('shell','getprop','ro.kernel.qemu').strip()!='1'):
        raise RuntimeError('Settings fault injection requires disposable API33 emulator')
    baseline=component_overrides(adb)
    if {class_name(c) for c in TARGETS} & (baseline[0] | baseline[1]):
        raise RuntimeError('Settings target had a pre-existing component override')
    check_resolvers(adb,set())
    return baseline


def observed_disabled(adb,baseline):
    enabled,disabled=component_overrides(adb)
    added=disabled-baseline[1]
    if enabled!=baseline[0] or not baseline[1]<=disabled or added-{class_name(c) for c in TARGETS}:
        raise RuntimeError('Unexpected Settings override change')
    return {c for c in TARGETS if class_name(c) in added}


def change_component(adb,action,component,state):
    if component not in TARGETS:raise RuntimeError('Unexpected Settings component')
    # adb joins arguments for the remote shell; quote literal '$' in activity.
    output=adb('shell','pm',action,'--user','0',shlex.quote(component)).strip()
    if output!=f'Component {{{SETTINGS}/{class_name(component)}}} new state: {state}':
        raise RuntimeError('Settings component state change not confirmed')


def disable_target(adb,baseline,component):
    before=observed_disabled(adb,baseline)
    if component not in TARGETS or component in before:raise RuntimeError('Unexpected Settings disable request')
    check_resolvers(adb,before)
    change_component(adb,'disable',component,'disabled')
    if observed_disabled(adb,baseline)!=before|{component}:raise RuntimeError('Exact component disable not observed')
    check_resolvers(adb,before|{component})


def restore_settings(adb,baseline):
    """Returns True only if already clean; repairs exact own fault otherwise."""
    before=component_overrides(adb)
    # Repair our two scoped components even if an unrelated override changed;
    # never alter unrelated state, and fail closed on any residual difference.
    for component in TARGETS:
        if class_name(component) in before[0] | before[1]:
            change_component(adb,'default-state',component,'default')
    if component_overrides(adb)!=baseline:raise RuntimeError('Original Settings component state not restored')
    check_resolvers(adb,set())
    return before==baseline


def confirm_app_settings(ux,wait_until,category,expected):
    """The activity class alone could be the notification page of another app."""
    wait_until(lambda:ux.focused_component()==expected
               and len(ux.candidates('pulse',package=SETTINGS))==1,
               'exact pulse native notification app header')
    title='Individual sound '+category[-12:]
    for attempt in range(5):
        if ux.focused_component()!=expected:raise RuntimeError('Native app settings focus lost')
        matches=ux.candidates(title,package=SETTINGS)
        if len(matches)==1:return
        if matches or attempt==4:break
        views=[ux.bounds(n) for n in ux.nodes() if n.get('package')==SETTINGS
               and n.get('scrollable')=='true' and n.get('resource-id')==SETTINGS+':id/recycler_view' and ux.bounds(n)]
        if len(views)!=1:raise RuntimeError('Unique native app settings viewport not observed')
        a,b,c,d=views[0]
        ux.adb('shell','input','swipe',str((a+c)//2),str(b+3*(d-b)//4),
               str((a+c)//2),str(b+(d-b)//4),'400')
        wait_until(lambda:ux.focused_component()==expected,'same native app settings after swipe',8)
    raise RuntimeError('Exact selected personal category absent from pulse notification settings')


def settings_failure_case(ux,wait_until):
    owners,deliver,_=start_personal_case(ux,wait_until)
    category,prefs=single_tone_rule(ux,wait_until,owners[102])
    routes={(owners[102],42):category}
    baseline=settings_baseline(ux.adb)
    def guard():guard_state(ux,prefs)
    def controls():
        for uid in (102,101):
            deliver(uid,'first-low',routes)
            guard()
    def require_fault(disabled):
        if observed_disabled(ux.adb,baseline)!=disabled:raise RuntimeError('Settings fault state changed')
        check_resolvers(ux.adb,disabled)
    def configure(status,component=None,*,disabled):
        guard()
        require_fault(disabled)
        counters=ux.control('/stats')
        keys=set(ux.adb('shell','cmd','notification','list').splitlines())
        ux.tap(_scroll_action(ux,'Configure in Android',APP,'Individual sounds',wait_until))
        if component:
            expected=SETTINGS+'/'+class_name(component)
            wait_until(lambda:ux.focused_component()==expected,'exact expected native settings activity')
            if component==APP_COMPONENT:
                confirm_app_settings(ux,wait_until,category,expected)
            elif component==CHANNEL_COMPONENT:
                wait_until(
                    lambda:len(ux.candidates('Individual sound '+category[-12:],package=SETTINGS))==1,
                    'exact restored personal native category')
            ux.back()
        wait_until(lambda:_focus(ux,APP) and ux.candidates('Individual sounds')
                   and len(ux.candidates(status,package=APP))==1
                   and all(not ux.candidates(other,package=APP) for other in (SUCCESS_STATUS,FALLBACK_STATUS,FAILED_STATUS) if other!=status),
                   'actual exact app settings result')
        return_rule(ux,wait_until,category,prefs)
        if (not local_effects_unchanged(counters,ux.control('/stats'))
                or set(ux.adb('shell','cmd','notification','list').splitlines())-keys):
            raise RuntimeError('Settings action caused unexpected delivery/network side effect')
        guard()
        require_fault(disabled)
    controls()
    try:
        disable_target(ux.adb,baseline,CHANNEL_COMPONENT)
        configure(FALLBACK_STATUS,APP_COMPONENT,disabled={CHANNEL_COMPONENT})
        controls()
        disable_target(ux.adb,baseline,APP_COMPONENT)
        configure(FAILED_STATUS,disabled=set(TARGETS))
        controls()
    finally:
        restore_settings(ux.adb,baseline)
    configure(SUCCESS_STATUS,CHANNEL_COMPONENT,disabled=set())
    controls()
    print('Actual channel Settings fallback, both intents unavailable, honest status, original resolver and selected/peer routes restored',flush=True)
