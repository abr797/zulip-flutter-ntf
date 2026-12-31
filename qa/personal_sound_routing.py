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

SUITE = 'ux-personal-sounds-routing'
SETTINGS = 'com.android.settings'
PICKERS = {SETTINGS, 'com.android.providers.media',
           'com.android.providers.media.module', 'com.android.soundpicker',
           'com.google.android.soundpicker'}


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


def _scroll_action(ux, text, package, page, wait_until):
    """Bounded viewport gestures only on the confirmed page and unique list."""
    for attempt in range(4):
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
        if matches or attempt == 3:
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


def _radio_options(ux, package):
    nodes = [n for n in ux.nodes() if n.get('package') == package and ux.bounds(n)]
    parents = {child:parent for parent in nodes for child in list(parent)}
    options = []
    for radio in nodes:
        if (radio.get('checkable') != 'true' or radio.get('enabled') != 'true'
                or radio.get('class') not in ('android.widget.RadioButton',
                                              'android.widget.CheckedTextView')):
            continue
        row = radio
        while row is not None and row.get('clickable') != 'true':
            row = parents.get(row)
        if row is None or row.get('scrollable') == 'true' or row.get('enabled') != 'true':
            continue
        if sum(n.get('checkable') == 'true' for n in row.iter('node')) != 1:
            continue
        labels = {n.get('text','').strip() for n in row.iter('node') if n.get('text','').strip()}
        if len(labels) != 1:
            continue
        label = next(iter(labels))
        options.append((label, radio.get('checked'), row))
    return options


def select_tone(ux, category, before, excluded, wait_until):
    title = 'Individual sound '+category[-12:]
    wait_until(lambda: _focus(ux, SETTINGS) and ux.candidates(title,package=SETTINGS),
               'exact personal Android category')
    if ux.preferences() != before or not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Category preconditions changed')
    sound = _scroll_action(ux,'Sound',SETTINGS,title,wait_until)
    if (ux.preferences() != before or not _focus(ux,SETTINGS)
            or not ux.candidates(title,package=SETTINGS)
            or not ux.granted() or ux.zen() != '0'):
        raise RuntimeError('Unexpected OS preference transition before tone choice')
    ux.tap(sound)
    def choices():
        focused = ux.focused_component()
        package = focused.split('/',1)[0] if focused else None
        if package not in PICKERS:
            return None
        opts = _radio_options(ux, package)
        if len([o for o in opts if o[1]=='true']) != 1:
            return None
        for label, checked, row in opts:
            if (checked == 'false' and label not in excluded
                    and not re.search(r'default|none|silent|add notification',label,re.I)
                    and sum(o[0]==label for o in opts)==1):
                return package,label,row
        return None
    picker,label,row = wait_until(choices,'unique enabled unselected native tone',20)
    if not _focus(ux,picker):
        raise RuntimeError('Tone picker focus changed')
    ux.tap(row)
    def selected():
        if not _focus(ux,picker):
            return False
        options = _radio_options(ux,picker)
        return [o[0] for o in options if o[1]=='true'] == [label]
    wait_until(selected,'actual selected native tone radio',15)
    ux.tap(wait_until(lambda: _exact_action(ux,'OK',picker) if selected() else None,
                      'native tone confirmation',15))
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

def routing_case(ux, wait_until, observe_notice):
    """Real Android route; runner must install verified exact candidate first."""
    if not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Expected settled permission and normal DND')
    owners = {}
    seen = set()

    def deliver(uid, case, rules, *, intercepted=False):
        offset, _, name, _, *_ = CASES[case]
        old = ux.adb('shell','cmd','notification','list').splitlines()
        count = ux.control('/stats')['publishes']
        result = ux.control('/personal-sound-publish',{'user':uid,'case':case})
        event = result.get('event_id','')
        if (result.get('sent') != 1 or result.get('failed') != 0
                or result.get('message_id') != uid*100+offset or event in seen
                or event_key(old,event) is not None):
            raise RuntimeError('Expected new exact synthetic bridge publication')
        seen.add(event)
        if ux.control('/stats')['publishes'] != {**count,str(uid):count[str(uid)]+1}:
            raise RuntimeError('Unexpected peer publication')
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
    ux.switch(102)
    ux.settings()
    ux.click('Notification sound',clickable=True)
    ux.tap(_scroll_action(ux,'Individual sounds',APP,'Notification sound',wait_until))
    ux.node('No individual rules configured')
    chosen = set()
    rules = {}
    for channel,name in ((42,'qa-channel'),(43,'qa-projects')):
        old = ux.preferences()
        ux.tap(_scroll_action(ux,'Add',APP,'Individual sounds',wait_until))
        ux.node('Choose channel')
        ux.click(name,clickable=True)
        ux.contains('Create a separate Android category')
        if ux.preferences() != old:
            raise RuntimeError('Category created before explicit confirmation')
        ux.click('Configure in Android',clickable=True)
        def addition():
            if not _focus(ux,SETTINGS):
                return None
            return category_added(old,ux.preferences(),owners[102],channel)
        category = wait_until(addition,'one new exact personal category')
        prefs = ux.preferences()
        after,label = select_tone(ux,category,prefs,chosen,wait_until)
        chosen.add(label)
        rules[(owners[102],channel)] = category
        if _focus(ux,SETTINGS):
            ux.back()
        wait_until(lambda: _focus(ux,APP) and ux.candidates('Individual sounds'),
                   'return to app personal rule page')
        ux.contains('Category available · '+category[-12:])
        if ux.preferences() != after:
            raise RuntimeError('Personal tone choice changed after return')
        print('Observed actual personal tone transition and retained preference after return',flush=True)
        if channel == 42:
            selected_local_test(ux,wait_until,owners[102],category,after)
    first,second = (rules[(owners[102],c)] for c in (42,43))
    final = ux.preferences()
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
    personal_dnd_case(ux,wait_until,lambda intercepted: deliver(102,'first-low',rules,intercepted=intercepted),final)
    print('Stage B routing case: actual tone choices, routing, selected local test and OS DND PASS; physical audibility NOT RUN',flush=True)
