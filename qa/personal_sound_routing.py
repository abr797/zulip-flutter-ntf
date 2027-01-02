"""First Stage B device case: real user-selected tones and native routing.

Uses the already verified personal fixture and existing disposable device UI.
No product hooks, no shell writes to sound settings, no physical-audio claim.
A partial case is not full Stage B acceptance.
"""
import hashlib
import re

from personal_sound_evidence import (APP, PERSONAL, TAG, active_interception,
    concrete_tone, distinct_personal_tones, sound_only_transition)
from personal_sound_fixture import CASES
from native_tone_picker import SETTINGS, choose_tone

SUITE = 'ux-personal-sounds-routing'
FALLBACK_SUITE = 'ux-personal-sounds-fallback'
LIFECYCLE_SUITE = 'ux-personal-sounds-lifecycle'
DND_SUITE = 'ux-personal-sounds-dnd'
LOCAL_TEST_SUITE = 'ux-personal-sounds-local-test'
ORIGINAL_BLOCK_SUITE = 'ux-personal-sounds-original-block'
PERSONAL_BLOCK_SUITE = 'ux-personal-sounds-personal-block'
PERMISSION_SUITE = 'ux-personal-sounds-permission'
ORDINARY_EN_SUITE = 'ux-personal-sounds-ordinary-en'
ORDINARY_RU_SUITE = 'ux-personal-sounds-ordinary-ru'
RECOVERY_SUITE = 'ux-personal-sounds-recovery'
COLD_FALLBACK_SUITE = 'ux-personal-sounds-cold-fallback'
LIFETIME_SUITE = 'ux-personal-sounds-lifetime'
CAP_SUITE = 'ux-personal-sounds-cap'
SETTINGS_FAILURE_SUITE = 'ux-personal-sounds-settings-failure'
ACCESS_SUITE = 'ux-personal-sounds-access'
MISSING_SUITE = 'ux-personal-sounds-missing-category'
PERSONAL_SUITES = (SUITE, FALLBACK_SUITE, LIFECYCLE_SUITE, DND_SUITE, LOCAL_TEST_SUITE,
                   ORIGINAL_BLOCK_SUITE, PERSONAL_BLOCK_SUITE, PERMISSION_SUITE,
                   ORDINARY_EN_SUITE, ORDINARY_RU_SUITE, RECOVERY_SUITE, COLD_FALLBACK_SUITE, LIFETIME_SUITE, CAP_SUITE, SETTINGS_FAILURE_SUITE, ACCESS_SUITE, MISSING_SUITE)


def event_key(lines, event, owner=None):
    """Match the full active key, never a substring or an archive record."""
    if not re.fullmatch(r'[A-Za-z0-9]{12}', event):
        raise RuntimeError('Invalid synthetic event identity')
    matches = []
    for key in lines:
        fields = key.split('|')
        if len(fields) < 2 or fields[1] != APP or event not in key:
            continue
        tag = TAG.fullmatch(fields[3]) if len(fields) == 5 else None
        if not tag or tag[2] != event:
            # A different valid event may contain the same characters in
            # its owner or UID. It is not evidence of this event.
            if tag:
                continue
            raise RuntimeError('Malformed candidate notification key')
        if (fields[0] != '0' or fields[2] != '5133382'
                or not fields[4].isdigit() or (owner and tag[1] != owner)):
            raise RuntimeError('Wrong native notification identity')
        matches.append((key, tag[1]))
    if len(matches) > 1:
        raise RuntimeError('Duplicate active notification identity')
    return matches[0] if matches else None


LOCAL_EFFECT_COUNTERS = ('posts', 'post_attempts', 'forward_posts', 'publishes',
                         'history_count', 'navigation_reads', 'navigation_serial',
                         'numeric_reads', 'numeric_serial')


def local_test_key(before, after, owner):
    """Exactly one fresh reserved test identity from the chosen lifetime."""
    if not re.fullmatch(r'[0-9a-f]{64}', owner):
        raise RuntimeError('Invalid selected account lifetime')
    candidates = []
    for key in after:
        fields = key.split('|')
        if key in before or len(fields) < 2 or fields[1] != APP or ':test:' not in key:
            continue
        tag = TAG.fullmatch(fields[3]) if len(fields) == 5 else None
        if (not tag or tag[1] != owner or not tag[2].startswith('test:')
                or fields[0] != '0' or fields[2] != '5133382' or not fields[4].isdigit()):
            raise RuntimeError('Wrong or malformed fresh local-test identity')
        candidates.append(key)
    if len(candidates) > 1:
        raise RuntimeError('Multiple fresh local-test notifications')
    return candidates[0] if candidates else None


def local_effects_unchanged(before, after):
    """No synthetic publish, message write, enrollment or navigation side effect.

    Routine background event polling is not a local-test network claim.
    """
    return all(k in before and k in after and before[k] == after[k]
               for k in LOCAL_EFFECT_COUNTERS)


def selected_local_test(ux, wait_until, owner, category, prefs):
    # Execute while only the first configured rule exists: the actual Test
    # action must be unique, not a guessed index of two identical buttons.
    if not _focus(ux, APP) or ux.preferences() != prefs or not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Personal local test prerequisites changed')
    if not PERSONAL.fullmatch(category) or PERSONAL.fullmatch(category)[1] != owner:
        raise RuntimeError('Local test category does not belong to selected account')
    before = ux.control('/stats')
    keys = set(ux.adb('shell','cmd','notification','list').splitlines())
    ux.tap(_scroll_action(ux,'Test',APP,'Individual sounds',wait_until))
    ux.contains('Request sent to Android. Check notification and sound; this is not a delivery test.')
    key = wait_until(lambda: local_test_key(keys,
        ux.adb('shell','cmd','notification','list').splitlines(),owner),
        'one fresh selected-category local test')
    print('Observed unique fresh reserved local-test key and app confirmation',flush=True)
    wait_until(lambda: active_interception(
        ux.adb('shell','dumpsys','notification','--noredact'),key,category,3,
        local_test=True) is False, 'selected local test exact category and null contentIntent')
    if (local_test_key(keys,ux.adb('shell','cmd','notification','list').splitlines(),owner) != key
            or not local_effects_unchanged(before,ux.control('/stats'))
            or ux.preferences() != prefs or not ux.granted() or ux.zen() != '0'):
        raise RuntimeError('Unexpected local-test side effect or changed OS preferences')
    print('Actual selected-category local test: unique native record, null contentIntent, unchanged relevant synthetic counters',flush=True)


def category_added(before, after, owner, channel):
    """Exactly one newly created target category; preserve every peer."""
    if not re.fullmatch(r'[0-9a-f]{64}', owner) or type(channel) is not int or channel <= 0:
        return None
    digest = hashlib.sha256(f'{owner}:{channel}'.encode('ascii')).hexdigest()
    category = f'ntf-message-personal-{owner}-{digest}'
    if (category in before or set(after) != set(before) | {category}
            or any(after[k] != v for k, v in before.items())):
        return None
    row = after[category]
    if (row[1:3] != (3, 'false') or not row[3].startswith("NotificationChannel{mId='"+category+"',")
            or re.findall(r'\bmDeleted=([^,}]+)', row[3]) != ['false']):
        return None
    return category


def expected_route(case, owner, rules):
    """Independent expected route from the approved fixture, not app output."""
    _, channel, _, priority, *_ = CASES[case]
    category = rules.get((owner, channel))
    return (category, 3) if category else (f'ntf-message-{priority}', min(priority, 4))


def _focus(ux, package):
    component = ux.focused_component()
    return bool(component and component.startswith(package+'/'))


def _exact_action(ux, text, package):
    nodes = ux.candidates(text, package=package, clickable=True)
    return nodes[0] if len(nodes) == 1 and nodes[0].get('enabled') == 'true' else None


def _scroll_action(ux, text, package, page, wait_until, *, max_swipes=3):
    """Bounded viewport gestures only on the confirmed page and unique list."""
    for attempt in range(max_swipes+1):
        if not _focus(ux, package) or not ux.candidates(page, package=package):
            raise RuntimeError('Expected settings page not focused')
        if package == SETTINGS and text == 'Sound':
            # Native Preference labels need not themselves be clickable.
            # Use the same exact enabled label contract as default_sound_node.
            matches = ux.candidates(text, package=package)
            print('Native Sound selector:', {'attempt': attempt,
                'exact': len(matches),
                'enabled': sum(n.get('enabled') == 'true' for n in matches),
                'clickable': sum(n.get('clickable') == 'true' for n in matches)}, flush=True)
            node = matches[0] if len(matches) == 1 and matches[0].get('enabled') == 'true' else None
        else:
            node = _exact_action(ux, text, package)
            matches = ux.candidates(text, package=package) if node is None else []
        if node is not None:
            return node
        if len(matches)==1 and package==APP and text=='Add':
            return wait_until(lambda: _exact_action(ux,text,package)
                              if _focus(ux,package) and ux.candidates(page,package=package) else None,
                              'settled unique Add action')
        if matches or attempt == max_swipes:
            break
        views = [ux.bounds(n) for n in ux.nodes() if n.get('package') == package
                 and n.get('scrollable') == 'true' and ux.bounds(n)
                 and (package != SETTINGS or n.get('resource-id') == SETTINGS+':id/recycler_view')]
        if len(views) != 1:
            raise RuntimeError('Unique settings viewport not observed')
        a,b,c,d = views[0]
        ux.adb('shell','input','swipe',str((a+c)//2),str(b+3*(d-b)//4),
               str((a+c)//2),str(b+(d-b)//4),'400')
        # The next snapshot must still identify the same page.
        wait_until(lambda: _focus(ux, package) and ux.candidates(page,package=package),
                   'same focused settings page after swipe', 8)
    raise RuntimeError('Unique enabled settings action not observed')


def select_tone(ux, category, before, excluded, wait_until):
    title = 'Individual sound '+category[-12:]
    wait_until(lambda: _focus(ux, SETTINGS) and ux.candidates(title,package=SETTINGS),
               'exact personal Android category')
    if ux.preferences() != before or not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Category preconditions changed')
    _scroll_action(ux,'Sound',SETTINGS,title,wait_until)
    if (ux.preferences() != before or not _focus(ux,SETTINGS)
            or not ux.candidates(title,package=SETTINGS)
            or not ux.granted() or ux.zen() != '0'):
        raise RuntimeError('Unexpected OS preference transition before tone choice')
    # Refresh the exact native target after the preference/page checks.
    sounds = ux.candidates('Sound', package=SETTINGS)
    if (len(sounds) != 1 or sounds[0].get('enabled') != 'true'
            or not _focus(ux, SETTINGS) or ux.preferences() != before
            or not ux.granted() or ux.zen() != '0'):
        raise RuntimeError('Unique enabled native Sound no longer observed')
    ux.tap(sounds[0])
    label, _ = choose_tone(ux, wait_until, excluded, before)
    def changed():
        current = ux.preferences()
        return current if sound_only_transition(before,current,category) else None
    after = wait_until(changed,'exact user sound-only transition')
    if not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Permission or DND changed')
    return after,label


def personal_dnd_case(ux, wait_until, deliver, final):
    if ux.zen() != '0' or ux.preferences() != final or not ux.granted():
        raise RuntimeError('Normal DND control prerequisites changed')
    # Same actual selected category, three independent fresh events with
    # normal -> total-silence -> restored normal OS state. Never equate
    # notification presence with audible playback.
    deliver(False)
    try:
        ux.adb('shell','cmd','notification','set_dnd','none')
        wait_until(lambda: ux.zen() == '2','actual total-silence DND enabled')
        if ux.preferences() != final or not ux.granted():
            raise RuntimeError('DND unexpectedly changed channel or permission preferences')
        deliver(True)
        if ux.zen() != '2' or ux.preferences() != final or not ux.granted():
            raise RuntimeError('DND interception prerequisites changed')
    finally:
        ux.adb('shell','cmd','notification','set_dnd','off')
        wait_until(lambda: ux.zen() == '0','original DND restored')
        if ux.preferences() != final or not ux.granted():
            raise RuntimeError('DND restoration changed other preferences')
    deliver(False)
    if ux.zen() != '0' or ux.preferences() != final or not ux.granted():
        raise RuntimeError('Restored DND control changed preferences')

def publish_personal(ux, uid, case, seen):
    """Actual exact fresh bridge publication, not evidence of display."""
    offset, _, name, _, *_ = CASES[case]
    old = ux.adb('shell','cmd','notification','list').splitlines()
    count = ux.control('/stats')['publishes']
    result = ux.control('/personal-sound-publish',{'user':uid,'case':case})
    event = result.get('event_id','')
    if (result.get('sent') != 1 or result.get('failed') != 0
            or result.get('message_id') != uid*100+offset
            or not re.fullmatch(r'QA[0-9]{10}',event) or event in seen
            or event_key(old,event) is not None):
        raise RuntimeError('Expected new exact synthetic bridge publication')
    seen.add(event)
    if ux.control('/stats')['publishes'] != {**count,str(uid):count[str(uid)]+1}:
        raise RuntimeError('Unexpected peer publication')
    return name,event


def start_personal_case(ux, wait_until):
    """Fresh enrolled accounts, exact ordinary routes and independent delivery observer."""
    if not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Expected settled permission and normal DND')
    owners = {}
    seen = set()

    def deliver(uid, case, rules, *, intercepted=False):
        name,event = publish_personal(ux,uid,case,seen)
        key,owner = wait_until(lambda: event_key(
            ux.adb('shell','cmd','notification','list').splitlines(),event,owners.get(uid)),
            'fresh exact active Android notification')
        owners.setdefault(uid,owner)
        category,importance = expected_route(case,owner,rules)
        wait_until(lambda: active_interception(
            ux.adb('shell','dumpsys','notification','--noredact'),key,category,importance) is intercepted,
            'exact native channel/importance and expected DND interception')
        print(f'Observed real Android routing: account={uid}, case={case}',flush=True)
        return name,event

    # No rules: materialize every ordinary priority on account 102 and prove
    # a distinct lifetime on account 101 using a fresh ordinary message.
    for case in ('fallback-min','fallback-low','fallback-default','fallback-high','fallback-max'):
        deliver(102,case,{})
    deliver(101,'first-low',{})
    if owners[101] == owners[102]:
        raise RuntimeError('Different enrolled account lifetimes not observed')
    before = ux.preferences()
    if any(k.startswith('ntf-message-personal-') for k in before):
        raise RuntimeError('Personal category created without explicit rule')
    return owners, deliver, before


def open_rules(ux, wait_until, *, uid=102):
    ux.switch(uid)
    ux.settings()
    ux.click('Notification sound',clickable=True)
    ux.tap(_scroll_action(ux,'Individual sounds',APP,'Notification sound',wait_until))
    ux.contains('System restrictions and blocks on the original priority still apply.')


def fallback_case(ux, wait_until):
    """No personal rules: prove all five ordinary routes and both lifetimes."""
    _, _, before = start_personal_case(ux,wait_until)
    open_rules(ux,wait_until)
    ux.node('No individual rules configured')
    if ux.preferences() != before or not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Empty rules page changed ordinary preferences')
    print('Actual empty rules and all five ordinary routes, distinct account lifetimes PASS',flush=True)


def add_rule(ux, wait_until, owner, channel, name, *, max_swipes=3):
    """Explicit UI confirmation; prove exact new target and unchanged peer categories."""
    old = ux.preferences()
    ux.tap(_scroll_action(ux,'Add',APP,'Individual sounds',wait_until,max_swipes=max_swipes))
    ux.node('Choose channel')
    ux.click(name,clickable=True)
    ux.contains('Create a separate Android category with its own sound and importance')
    if ux.preferences() != old:
        raise RuntimeError('Category created before explicit confirmation')
    ux.click('Configure in Android',clickable=True)
    def addition():
        if not _focus(ux,SETTINGS):
            return None
        prefs = ux.preferences()
        category = category_added(old,prefs,owner,channel)
        return (category,prefs) if category else None
    return wait_until(addition,'one new exact personal category')


def return_rule(ux, wait_until, category, prefs):
    if _focus(ux,SETTINGS):
        ux.back()
    wait_until(lambda: _focus(ux,APP) and ux.candidates('Individual sounds'),
               'return to app personal rule page')
    ux.contains('Category available · '+category[-12:])
    if ux.preferences() != prefs or not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Personal preferences changed after return')


def single_tone_rule(ux, wait_until, owner):
    open_rules(ux,wait_until)
    ux.node('No individual rules configured')
    category, prefs = add_rule(ux,wait_until,owner,42,'qa-channel')
    after,_ = select_tone(ux,category,prefs,set(),wait_until)
    return_rule(ux,wait_until,category,after)
    return category, after


def lifecycle_case(ux, wait_until):
    """Disable, re-enable via UI and restart with the same concrete native preference."""
    owners, deliver, _ = start_personal_case(ux,wait_until)
    owner = owners[102]
    category, prefs = single_tone_rule(ux,wait_until,owner)
    rules = {(owner,42):category}
    def unchanged(label):
        if ux.preferences() != prefs or not ux.granted() or ux.zen() != '0':
            raise RuntimeError(label+' changed personal/peer preferences, permission or DND')
    def send(uid, routes):
        deliver(uid,'first-low',routes)
        unchanged('Delivery')
    send(102,rules)
    ux.tap(_scroll_action(ux,'Use ordinary sound',APP,'Individual sounds',wait_until))
    ux.contains('Its Android category settings will be retained.')
    unchanged('Before removal confirmation')
    ux.click('Cancel',clickable=True)
    ux.contains('Category available · '+category[-12:])
    unchanged('Cancelled removal')
    send(102,rules)
    ux.tap(_scroll_action(ux,'Use ordinary sound',APP,'Individual sounds',wait_until))
    ux.click('Remove rule',clickable=True)
    ux.node('No individual rules configured')
    unchanged('Disable')
    send(102,{})
    ux.tap(_scroll_action(ux,'Add',APP,'Individual sounds',wait_until))
    ux.node('Choose channel')
    ux.click('qa-channel',clickable=True)
    ux.contains('Create a separate Android category with its own sound and importance')
    unchanged('Before re-enable confirmation')
    ux.click('Configure in Android',clickable=True)
    title = 'Individual sound '+category[-12:]
    wait_until(lambda: _focus(ux,SETTINGS) and ux.candidates(title,package=SETTINGS),
               'same exact existing category on re-enable')
    return_rule(ux,wait_until,category,prefs)
    send(102,rules)
    stats = ux.control('/stats')
    ux.restart()
    ux.wait_state(lambda state: all(state['active'][str(uid)] >= 1
                      and state['subscriptions'][str(uid)] > stats['subscriptions'][str(uid)]
                      for uid in (101,102)) and state['logins'] == stats['logins']
                      and state['post_attempts'] == stats['post_attempts'],
                  'both new isolated subscriptions without reenrollment after restart')
    unchanged('Restart')
    send(102,rules)
    send(101,rules)
    open_rules(ux,wait_until)
    ux.contains('Category available · '+category[-12:])
    unchanged('Reopening rule after restart')
    print('Actual disable/re-enable, stable choice, restart and peer fallback PASS',flush=True)


def local_test_case(ux, wait_until):
    """Selected rule local test independently of native ringtone-picker success."""
    owners, _, _ = start_personal_case(ux,wait_until)
    open_rules(ux,wait_until)
    ux.node('No individual rules configured')
    category, prefs = add_rule(ux,wait_until,owners[102],42,'qa-channel')
    return_rule(ux,wait_until,category,prefs)
    selected_local_test(ux,wait_until,owners[102],category,prefs)


def dnd_case(ux, wait_until):
    """Independent single selected tone and normal/total-silence/restoration."""
    owners, deliver, _ = start_personal_case(ux,wait_until)
    category, prefs = single_tone_rule(ux,wait_until,owners[102])
    rules = {(owners[102],42):category}
    personal_dnd_case(ux,wait_until,
                      lambda intercepted: deliver(102,'first-low',rules,intercepted=intercepted),prefs)
    print('Actual personal DND interception and restoration PASS; physical audio NOT RUN',flush=True)


def routing_case(ux, wait_until, observe_notice):
    """Real Android route; runner must install verified exact candidate first."""
    owners, deliver, _ = start_personal_case(ux,wait_until)
    open_rules(ux,wait_until)
    ux.node('No individual rules configured')
    chosen = set()
    rules = {}
    for channel,name in ((42,'qa-channel'),(43,'qa-projects')):
        category, prefs = add_rule(ux,wait_until,owners[102],channel,name)
        after,label = select_tone(ux,category,prefs,chosen,wait_until)
        chosen.add(label)
        rules[(owners[102],channel)] = category
        return_rule(ux,wait_until,category,after)
        print('Observed actual personal tone transition and retained preference after return',flush=True)
    first,second = (rules[(owners[102],c)] for c in (42,43))
    final = after
    if ux.preferences() != final:
        raise RuntimeError('Final validated tone snapshot changed before routing')
    if not distinct_personal_tones(first,final[first],second,final[second]):
        raise RuntimeError('Two distinct concrete user-selected system sounds not proven')
    # Fresh actual same-priority messages and ordinary fallback, plus high/max
    # selected and ordinary controls. No extra personal category on receipt.
    for uid,case in ((102,'first-low'),(102,'second-low'),(102,'fallback-low'),
                     (102,'first-high'),(102,'second-max'),(102,'fallback-high'),
                     (102,'fallback-max'),(101,'second-low'),(101,'first-high')):
        name,event = deliver(uid,case,rules)
        if uid==102 and case in ('first-low','second-low'):
            observe_notice(f'QA personal {uid} {case}',event,f'Zulip · #{name} · qa-sounds')
        if ux.preferences() != final:
            raise RuntimeError('Delivery changed OS preferences')
    if not ux.granted() or ux.zen()!='0':
        raise RuntimeError('Permission or DND changed during routing')
    print('Stage B routing case: actual tone choices and routing PASS; independent local test, DND and physical audio not covered by this case',flush=True)


def personal_case_checks(ux, wait_until, observe_notice, *, tap_selected=None, logout=None):
    """Same dispatch table exercised by host caller tests and managed_smoke."""
    from personal_sound_blocks import category_block_case, permission_block_case
    from personal_sound_ordinary import ordinary_case
    from personal_sound_recovery import recovery_case, cold_fallback_case
    from personal_sound_lifetime import lifetime_case
    from personal_sound_cap import cap_case
    from personal_sound_settings_failure import settings_failure_case
    from personal_sound_access import access_case
    from personal_sound_missing import missing_case
    return {SUITE:lambda:routing_case(ux,wait_until,observe_notice),
            FALLBACK_SUITE:lambda:fallback_case(ux,wait_until),
            LIFECYCLE_SUITE:lambda:lifecycle_case(ux,wait_until),
            DND_SUITE:lambda:dnd_case(ux,wait_until),
            LOCAL_TEST_SUITE:lambda:local_test_case(ux,wait_until),
            ORIGINAL_BLOCK_SUITE:lambda:category_block_case(ux,wait_until,original=True),
            PERSONAL_BLOCK_SUITE:lambda:category_block_case(ux,wait_until,original=False),
            PERMISSION_SUITE:lambda:permission_block_case(ux,wait_until),
            ORDINARY_EN_SUITE:lambda:ordinary_case(ux,wait_until,'en'),
            ORDINARY_RU_SUITE:lambda:ordinary_case(ux,wait_until,'ru'),
            RECOVERY_SUITE:lambda:recovery_case(ux,wait_until),
            COLD_FALLBACK_SUITE:lambda:cold_fallback_case(ux,wait_until,tap_selected),
            LIFETIME_SUITE:lambda:lifetime_case(ux,wait_until,logout),
            CAP_SUITE:lambda:cap_case(ux,wait_until),
            SETTINGS_FAILURE_SUITE:lambda:settings_failure_case(ux,wait_until),
            ACCESS_SUITE:lambda:access_case(ux,wait_until,observe_notice),
            MISSING_SUITE:lambda:missing_case(ux,wait_until)}


def personal_fixture_matches(accounts, suite):
    return len(accounts)==2 and all((a.get('personal_sounds') is True) ==
                                    (suite in PERSONAL_SUITES) for a in accounts)
