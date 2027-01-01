"""Actual signed-candidate negative-delivery scenarios on isolated API33.

Require real bridge publication and persisted exact reconnect cursor before
positive sentinel/peer controls. No shell writes of rules, channels or tones.
"""
import re
import time

from personal_sound_routing import (APP, SETTINGS, _focus, _scroll_action, add_rule,
    event_key, local_effects_unchanged, local_test_key, open_rules, publish_personal,
    return_rule, start_personal_case)

PERMISSION='android.permission.POST_NOTIFICATIONS'


def block_transition(before, after, category):
    """Exact live target importance/lock transition, with all peers unchanged."""
    if set(before)!=set(after) or category not in before:
        return False
    if any(before[k]!=after[k] for k in before if k!=category):
        return False
    old,new=before[category],after[category]
    if old[1] not in range(1,6) or new[1]!=0 or old[0]!=new[0] or old[2]!=new[2] or new[2]!='false':
        return False
    def fields(row,importance):
        line=row[3]
        if (not line.startswith("NotificationChannel{mId='"+category+"',")
                or re.findall(r'\bmDeleted=([^,}]+)',line)!=['false']
                or re.findall(r'\bmImportance=([^,}]+)',line)!=[str(importance)]
                or re.findall(r'\bmSound=([^,}]+)',line)!=[row[0]]
                or re.findall(r'\bmBypassDnd=([^,}]+)',line)!=['false']):
            return None
        locks=re.findall(r'\bmUserLockedFields=([0-9a-fA-F]+)(?=[,}])',line)
        return int(locks[0],16) if len(locks)==1 else None
    a,b=fields(old,old[1]),fields(new,new[1])
    if a is None or b != (a | 0x4): return False
    def stable(line): return re.sub(r'\bm(?:Importance|UserLockedFields)=[^,}]+','',line)
    return stable(old[3])==stable(new[3])


def permission_state(report):
    rows=re.findall(r'(?m)^[ \t]*android\.permission\.POST_NOTIFICATIONS: granted=(true|false), flags=\[([^\]\n]*)\][ \t]*$',report)
    if len(rows)!=1: raise RuntimeError('Unique live notification permission state not observed')
    granted, flags=rows[0]
    return granted=='true',{flag.strip() for flag in flags.split('|') if flag.strip()}


def absent(ux,event,owner):
    if event_key(ux.adb('shell','cmd','notification','list').splitlines(),event,owner) is not None:
        raise RuntimeError('Blocked event displayed or resurfaced')


def received_without_display(ux,uid,event,owner,guard):
    """Observe absence, force a real reconnect, require exact accepted cursor.

    Cursor is advanced by the actual client, not set by the test. An absent
    notification alone is insufficient. Do not send a sentinel until receipt.
    """
    for _ in range(8):
        guard()
        absent(ux,event,owner)
        time.sleep(1)
    account=str(uid)
    before=ux.control('/stats')
    if before['active'][account]<1:
        raise RuntimeError('No live stream before receipt readback')
    try:
        if ux.control('/stream-control',{'user':uid,'pause':True})!={'ok':True}:
            raise RuntimeError('Could not pause exact synthetic stream')
        ux.wait_state(lambda s:s['active'][account]==0,'exact synthetic stream paused',60)
        guard()
        absent(ux,event,owner)
    finally:
        if ux.control('/stream-control',{'user':uid,'pause':False})!={'ok':True}:
            raise RuntimeError('Could not restore exact synthetic stream')
    ux.wait_state(lambda s:s['active'][account]>=1
                  and s['subscriptions'][account]>before['subscriptions'][account]
                  and s['last_since_event'][account]==event,
                  'fresh reconnect with exact blocked-event cursor',120)
    guard()
    absent(ux,event,owner)


def block_category_ui(ux,wait_until,title,category,prefs):
    if (not _focus(ux,SETTINGS) or ux.preferences()!=prefs or not ux.granted()
            or ux.zen()!='0'):
        raise RuntimeError('Category block prerequisite changed')
    switch=ux.category_switch(title)
    if ux.preferences()!=prefs or not _focus(ux,SETTINGS) or not ux.granted() or ux.zen()!='0':
        raise RuntimeError('Category block prerequisite changed before tap')
    # Refresh the uniquely identified current master switch before actual tap.
    switch=ux.category_switch(title)
    if not _focus(ux,SETTINGS) or ux.preferences()!=prefs or not ux.granted() or ux.zen()!='0':
        raise RuntimeError('Category switch changed before tap')
    ux.tap(switch)
    after=wait_until(lambda: current if block_transition(prefs,current:=ux.preferences(),category) else None,
                     'exact master-switch target-only block')
    if not ux.granted() or ux.zen()!='0': raise RuntimeError('Unexpected global state change')
    return after


def guard_state(ux,prefs,granted=True):
    actual,_=permission_state(ux.adb('shell','dumpsys','package',APP))
    if ux.preferences()!=prefs or actual!=granted or ux.zen()!='0':
        raise RuntimeError('Case OS preferences, permission or DND changed')


def blocked_local_test(ux,wait_until,owner,status,guard):
    if not _focus(ux,APP): raise RuntimeError('App rule page not focused')
    guard()
    before=ux.control('/stats')
    keys=set(ux.adb('shell','cmd','notification','list').splitlines())
    ux.tap(_scroll_action(ux,'Test',APP,'Individual sounds',wait_until))
    ux.contains(status)
    for _ in range(3):
        guard()
        if local_test_key(keys,ux.adb('shell','cmd','notification','list').splitlines(),owner) is not None:
            raise RuntimeError('Blocked local test generated notification')
        time.sleep(1)
    if not local_effects_unchanged(before,ux.control('/stats')):
        raise RuntimeError('Blocked local test caused synthetic server side effects')


def category_block_case(ux,wait_until,*,original):
    owners,deliver,_=start_personal_case(ux,wait_until)
    owner=owners[102]
    open_rules(ux,wait_until)
    ux.node('No individual rules configured')
    category,prefs=add_rule(ux,wait_until,owner,42,'qa-channel')
    rules={(owner,42):category}
    return_rule(ux,wait_until,category,prefs)
    # First prove this exact route would display, not just a synthetic no-send.
    deliver(102,'first-high' if original else 'first-low',rules)
    guard_state(ux,prefs)
    if original:
        ux.back()
        ux.tap(_scroll_action(ux,'High priority',APP,'Notification sound',wait_until))
        wait_until(lambda:_focus(ux,SETTINGS),'native original category settings')
        target='ntf-message-4'
        title='ntfy messages (high priority)'
    else:
        ux.tap(_scroll_action(ux,'Configure in Android',APP,'Individual sounds',wait_until))
        wait_until(lambda:_focus(ux,SETTINGS),'native selected category settings')
        target=category
        title='Individual sound '+category[-12:]
    after=block_category_ui(ux,wait_until,title,target,prefs)
    guard=lambda:guard_state(ux,after)
    if _focus(ux,SETTINGS): ux.back()
    if original:
        wait_until(lambda:_focus(ux,APP) and ux.candidates('Notification sound'),'return to ordinary settings')
        ux.tap(_scroll_action(ux,'Individual sounds',APP,'Notification sound',wait_until))
        ux.contains('Category available · '+category[-12:])
    else:
        wait_until(lambda:_focus(ux,APP) and ux.candidates('Individual sounds'),'return to selected rules')
        ux.contains('Category blocked · '+category[-12:])
        blocked_local_test(ux,wait_until,owner,'Category blocked in Android.',guard)
    guard()
    _,event=publish_personal(ux,102,'first-high' if original else 'first-low',set())
    received_without_display(ux,102,event,owner,guard)
    # Allowed priority on same selected rule when only original p4 blocked,
    # or unselected ordinary control of same p2 if personal category blocked.
    deliver(102,'first-low' if original else 'fallback-low',rules)
    guard(); absent(ux,event,owner)
    deliver(101,'first-low',rules)
    guard(); absent(ux,event,owner)
    print('Exact original/personal block, receipt and allowed peer controls observed',flush=True)


def permission_block_case(ux,wait_until):
    owners,deliver,_=start_personal_case(ux,wait_until)
    owner=owners[102]
    open_rules(ux,wait_until)
    ux.node('No individual rules configured')
    category,prefs=add_rule(ux,wait_until,owner,42,'qa-channel')
    return_rule(ux,wait_until,category,prefs)
    rules={(owner,42):category}
    deliver(102,'first-low',rules)
    guard_state(ux,prefs)
    granted,initial_flags=permission_state(ux.adb('shell','dumpsys','package',APP))
    if not granted: raise RuntimeError('Initial permission not granted')
    introduced=[f for f in ('user-set','user-fixed') if f.upper().replace('-','_') not in initial_flags]
    initial=ux.control('/stats')
    def denied():
        guard_state(ux,prefs,False)
        _,flags=permission_state(ux.adb('shell','dumpsys','package',APP))
        if not {'USER_SET','USER_FIXED'} <= flags:
            raise RuntimeError('Settled denial flags not observed')
    try:
        ux.adb('shell','pm','revoke',APP,PERMISSION)
        ux.adb('shell','pm','set-permission-flags',APP,PERMISSION,'user-set','user-fixed')
        ux.restart()
        denied()
        ux.wait_state(lambda s:all(s['subscriptions'][str(uid)]>initial['subscriptions'][str(uid)]
                       and s['active'][str(uid)]>=1 for uid in (101,102))
                       and s['logins']==initial['logins'] and s['post_attempts']==initial['post_attempts'],
                       'both fresh receivers with settled permission denied',120)
        open_rules(ux,wait_until)
        blocked_local_test(ux,wait_until,owner,'Android notifications disabled.',denied)
        _,event=publish_personal(ux,102,'first-low',set())
        received_without_display(ux,102,event,owner,denied)
        _,peer=publish_personal(ux,101,'first-low',set())
        received_without_display(ux,101,peer,owners[101],denied)
        absent(ux,event,owner)
    finally:
        if introduced: ux.adb('shell','pm','clear-permission-flags',APP,PERMISSION,*introduced)
        ux.adb('shell','pm','grant',APP,PERMISSION)
        restored,flags=permission_state(ux.adb('shell','dumpsys','package',APP))
        if not restored or flags&{'USER_SET','USER_FIXED'}!=initial_flags&{'USER_SET','USER_FIXED'}:
            raise RuntimeError('Initial app permission not restored')
    ux.restart()
    ux.wait_state(lambda s:all(s['active'][str(uid)]>=1 for uid in (101,102))
                  and s['logins']==initial['logins'] and s['post_attempts']==initial['post_attempts'],
                  'both receivers after permission regrant',120)
    guard_state(ux,prefs)
    deliver(102,'first-low',rules)
    guard_state(ux,prefs)
    deliver(101,'first-low',rules)
    guard_state(ux,prefs)
    absent(ux,event,owner); absent(ux,peer,owners[101])
    print('Settled denial, exact blocked receipts, selected local test and regrant controls observed',flush=True)
