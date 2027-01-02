"""No-build actual audio path diagnostic on the verified public predecessor."""
import time

from emulator_audio import PulseOutput, verify_waveforms
from native_waveform_diagnostic import compare_native_groups
from audio_backend_probe import guest_policy, default_setting_value
from personal_sound_routing import APP, event_key
from personal_sound_evidence import active_interception
from predecessor_picker import picker_diagnostic


def capture_delivery(ux,output,action,label,*,silent,native_observer=None):
    # The complete PCM window, not just the active-record observation, must
    # contain precisely one bridge publication for this isolated account.
    before=ux.control('/stats')['publishes']
    result=output.capture(action,label,silent=silent,native_observer=native_observer)
    if ux.control('/stats')['publishes']!={**before,'102':before['102']+1}:
        raise RuntimeError('Unexpected bridge publication over complete PCM capture')
    return result


def audio_diagnostic(ux,wait_until):
    output=PulseOutput()
    policy=guest_policy(ux.adb('shell','dumpsys','audio'))
    default=default_setting_value(ux.adb('shell','settings','get','system','notification_sound'))
    if not policy['ready'] or default in (None,'null'):
        raise RuntimeError('Actual initial normal guest audio route/default not verified')
    print('[AUDIO] initial real delivery guest route:',policy,flush=True)
    seen=set()
    # Existing real low-priority route: category is materialized before
    # baseline and subsequently serves as a real quiet/negative control.
    initial=ux.adb('shell','cmd','notification','list').splitlines()
    counts=ux.control('/stats')['publishes']
    first=ux.real_notice(1,2)
    if event_key(initial,first) is not None or ux.control('/stats')['publishes']!={**counts,'102':counts['102']+1}:
        raise RuntimeError('Initial exact account publication not fresh')
    first_key,owner=wait_until(lambda:event_key(ux.adb('shell','cmd','notification','list').splitlines(),first),
                               'initial exact account notification identity')
    wait_until(lambda:active_interception(ux.adb('shell','dumpsys','notification','--noredact'),
                  first_key,'ntf-message-2',2) is False,'initial ordinary route')
    seen.add(first)
    groups={}
    native={}

    def guard(prefs):
        if (ux.preferences()!=prefs or not ux.granted() or ux.zen()!='0'
                or not (ux.focused_component() or '').startswith(APP+'/')
                or guest_policy(ux.adb('shell','dumpsys','audio'))!=policy
                or default_setting_value(ux.adb('shell','settings','get','system','notification_sound'))!=default):
            raise RuntimeError('Audio capture app/OS prerequisites changed')

    def delivery(kind,priority,prefs):
        guard(prefs)
        before=ux.control('/stats')['publishes']
        old=ux.adb('shell','cmd','notification','list').splitlines()
        event=ux.real_notice(kind,priority)
        if event in seen or event_key(old,event) is not None:
            raise RuntimeError('Not a fresh predecessor audio event')
        seen.add(event)
        observed=wait_until(lambda:event_key(ux.adb('shell','cmd','notification','list').splitlines(),event,owner),
                            'unique actual predecessor event identity')
        key,_=observed
        wait_until(lambda:active_interception(ux.adb('shell','dumpsys','notification','--noredact'),
                        key,f'ntf-message-{priority}',priority) is False,
                   'exact predecessor nonintercepted category/importance')
        if ux.control('/stats')['publishes']!={**before,'102':before['102']+1}:
            raise RuntimeError('Unexpected bridge publication during audio capture')
        guard(prefs)

    def capture(label,kind,priority,prefs,*,silent=False):
        # No picker preview, UI tap, host playback or other event is used in
        # this capture. Actual notification and native readback only.
        guard(prefs)
        time.sleep(6)
        guard(prefs)
        def remember(burst):
            if label in native:
                raise RuntimeError("Duplicate native capture label")
            native[label]=burst
        result=capture_delivery(ux,output,lambda:delivery(kind,priority,prefs),label,
                                silent=silent,native_observer=None if silent else remember)
        guard(prefs)
        return result

    def ordinary(prefs):
        groups['ordinary']=tuple(capture(f'ordinary-{i}',3,3,prefs) for i in (1,2))
        capture('low-quiet-before',1,2,prefs,silent=True)

    final=picker_diagnostic(ux,wait_until,observe_default=ordinary)
    a=[];b=[]
    # Alternate distinct selected categories so a stale sound or accidental
    # identical replay cannot satisfy the repeated capture criterion.
    for i in (1,2):
        a.append(capture(f'a-{i}',3,3,final))
        b.append(capture(f'b-{i}',2,4,final))
        capture(f'low-quiet-{i}',1,2,final,silent=True)
    groups.update(a=tuple(a),b=tuple(b))
    # #27 ruled out simple global clock scaling. Compare native 48 kHz
    # output before the box filter with the same captures at 4 kHz.
    # Original waveform acceptance and signing boundary stay unchanged.
    original_error=None
    try:
        metrics=verify_waveforms(groups)
    except RuntimeError as error:
        original_error=error
        print('[AUDIO] Original full-wave correlation FAIL:',str(error),flush=True)
    else:
        print('[AUDIO] Original full-wave correlation PASS on this run:',metrics,flush=True)
    try:
        expected={f"{kind}-{i}" for kind in groups for i in (1,2)}
        if set(native)!=expected:
            raise RuntimeError("Missing or unexpected native capture labels")
        native_groups={k:tuple(native[f"{k}-{i}"] for i in (1,2)) for k in groups}
        for row in compare_native_groups(native_groups,groups):
            print('[48K-DIAG] actual full-burst comparison:',row,flush=True)
    finally:
        if original_error is not None:
            raise original_error
    print('[AUDIO] Original correlation gate PASS on this diagnostic run only; prior #26/#27 FAIL requires measured resolution; signed Stage B/Owner speaker NOT RUN',flush=True)
