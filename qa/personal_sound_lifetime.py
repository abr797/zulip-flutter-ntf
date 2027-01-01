"""Actual active and disabled personal categories across scoped logout/relogin."""
import re

from personal_sound_routing import (APP, _focus, _scroll_action, add_rule, open_rules,
    return_rule, select_tone, single_tone_rule, start_personal_case)
from personal_sound_blocks import guard_state
from personal_sound_evidence import PERSONAL, TAG


def removed_categories(before,after,owner,targets):
    """Android may retain deleted tombstones; no live old category or peer mutation."""
    owned={k for k in before if PERSONAL.fullmatch(k) and PERSONAL.fullmatch(k)[1]==owner}
    if not owned or owned!=targets or set(after)-set(before) or set(before)-set(after)-targets:
        return False
    if any(before[k]!=after[k] for k in before if k not in targets):return False
    for target in targets:
        old=before[target][3]
        if (not old.startswith("NotificationChannel{mId='"+target+"',")
                or re.findall(r'\bmDeleted=([^,}]+)',old)!=['false']):return False
        if target in after:
            row=after[target][3]
            if (not row.startswith("NotificationChannel{mId='"+target+"',")
                    or re.findall(r'\bmDeleted=([^,}]+)',row)!=['true']):return False
    return True


def scoped_active_keys(lines,owner):
    """All active message/local-test keys of the exact old lifetime."""
    if not re.fullmatch(r'[0-9a-f]{64}',owner):raise RuntimeError('Invalid lifetime scope')
    result=set()
    for key in lines:
        fields=key.split('|')
        if len(fields)<2 or fields[1]!=APP or 'ntf-message:'+owner+':' not in key:continue
        tag=TAG.fullmatch(fields[3]) if len(fields)==5 else None
        if not tag or fields[0]!='0' or fields[2]!='5133382' or tag[1]!=owner or not fields[4].isdigit() or key in result:
            raise RuntimeError('Malformed or duplicate active old lifetime key')
        result.add(key)
    return result


def lifetime_files_clean(records,canaries):
    """Separate nontrivial ciphertext records; don't print bytes or canaries."""
    return (set(records)=={101,102} and records[101]!=records[102] and all(
        isinstance(raw,bytes) and len(raw)>28 and all(c and c.encode() not in raw for c in canaries)
        for raw in records.values()) and bool(canaries))


def exit_home(ux,wait_until):
    # Bounded normal user Back to the actual Inbox before account switching.
    for _ in range(6):
        if not _focus(ux,APP):raise RuntimeError('App focus lost before account chooser')
        if ux.candidates('Inbox',clickable=True):
            ux.node('Inbox',bottom=True)
            return
        ux.back()
        wait_until(lambda:_focus(ux,APP),'return to focused app')
    raise RuntimeError('Inbox not reached from personal settings')


def lifetime_case(ux,wait_until,logout):
    owners,deliver,_=start_personal_case(ux,wait_until)
    peer,prefs=single_tone_rule(ux,wait_until,owners[102])
    guard_state(ux,prefs)
    exit_home(ux,wait_until)
    open_rules(ux,wait_until,uid=101)
    ux.node('No individual rules configured')
    disabled,prefs=add_rule(ux,wait_until,owners[101],43,'qa-projects')
    return_rule(ux,wait_until,disabled,prefs)
    routes={(owners[102],42):peer,(owners[101],43):disabled}
    _,old_disabled=deliver(101,'second-low',routes)
    guard_state(ux,prefs)
    # Disable the only current rule, retaining its exact category. Then add
    # a different active one; no ambiguous repeated button on a multi-rule list.
    ux.tap(_scroll_action(ux,'Use ordinary sound',APP,'Individual sounds',wait_until))
    ux.contains('Its Android category settings will be retained.')
    guard_state(ux,prefs)
    ux.click('Remove rule',clickable=True)
    ux.node('No individual rules configured')
    guard_state(ux,prefs)
    routes.pop((owners[101],43))
    _,disabled_fallback=deliver(101,'second-low',routes)
    guard_state(ux,prefs)
    active,prefs=add_rule(ux,wait_until,owners[101],42,'qa-channel')
    tuned,_=select_tone(ux,active,prefs,set(),wait_until)
    return_rule(ux,wait_until,active,tuned)
    routes[(owners[101],42)]=active
    outstanding={}
    for uid in (101,102):
        _,outstanding[uid]=deliver(uid,'first-low',routes)
        guard_state(ux,tuned)
    exit_home(ux,wait_until)
    guard_state(ux,tuned)
    # The existing real logout/relogin seam performs account, ciphertext,
    # receiver, stale-event and actual post-relogin SystemUI tap checks.
    logout(personal={'owners':owners,'prefs':tuned,'active':active,'disabled':disabled,
                     'peer':peer,'events':outstanding,'disabled_events':{old_disabled,disabled_fallback}})
