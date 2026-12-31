"""One disposable API33 predecessor picker probe, not feature acceptance.

Replays the current routing selector unchanged against two ordinary categories
on the verified released APK. No shell writes to sound or app preferences.
Only allowlisted structural counts are emitted, never text, URI or identities.
"""
from collections import Counter
import re

from personal_sound_routing import APP, SETTINGS, PICKERS, _radio_options, _scroll_action
from personal_sound_evidence import concrete_tone, _preference

RADIOS = ('android.widget.RadioButton', 'android.widget.CheckedTextView')
CATEGORIES = (('ntfy messages (default priority)', 'ntf-message-3', 3),
              ('ntfy messages (high priority)', 'ntf-message-4', 4))
LIST_CLASSES = {'android.widget.ListView', 'android.widget.RecyclerView',
                'androidx.recyclerview.widget.RecyclerView', 'android.widget.ScrollView'}
RESERVED = re.compile(r'default|none|silent|add notification', re.I)


def observe(ux, excluded):
    # A single snapshot for counts and the exact existing selector.
    component = ux.focused_component()
    package = component.split('/', 1)[0] if component else None
    if package not in PICKERS:
        print('[PICKER] focus=unknown-or-nonpicker', flush=True)
        return None
    nodes = [n for n in ux.nodes() if n.get('package') == package]
    status = ux.ui_dump_status()
    if not re.fullmatch(r'[1-9][0-9]* nodes', status) or not nodes:
        print('[PICKER] UI dump unavailable/empty', flush=True)
        return None
    if ux.focused_component() != component:
        print('[PICKER] focus=changed', flush=True)
        return None

    class Snapshot:
        def nodes(self): return nodes
        def bounds(self, node): return ux.bounds(node)

    opts = _radio_options(Snapshot(), package)
    visible = [n for n in nodes if ux.bounds(n)]
    checkable = [n for n in nodes if n.get('checkable') == 'true']
    allowed = [n for n in visible if n.get('checkable') == 'true'
               and n.get('class') in RADIOS and n.get('enabled') == 'true']
    # Explain shape rejection at the same seam (diagnostic counts only).
    parents = {child:parent for parent in visible for child in list(parent)}
    rejected = Counter()
    for radio in allowed:
        row = radio
        while row is not None and row.get('clickable') != 'true':
            row = parents.get(row)
        if row is None:
            rejected['no-clickable-ancestor'] += 1
        elif row.get('scrollable') == 'true' or row.get('enabled') != 'true':
            rejected['scrollable-or-disabled-row'] += 1
        elif sum(n.get('checkable') == 'true' for n in row.iter('node')) != 1:
            rejected['ambiguous-checkable-row'] += 1
        elif len({n.get('text','').strip() for n in row.iter('node')
                  if n.get('text','').strip()}) != 1:
            rejected['missing-or-multiple-labels'] += 1
    checked = [o for o in opts if o[1] == 'true']
    eligible = [o for o in opts if o[1] == 'false' and o[0] not in excluded
                and not RESERVED.search(o[0]) and sum(x[0] == o[0] for x in opts) == 1]
    # Record reasons that the original selector can fail, not the content.
    class_counts = Counter((n.get('class') if n.get('class') in RADIOS else 'other',
                            n.get('checked') if n.get('checked') in ('true','false') else 'unknown',
                            n.get('enabled') if n.get('enabled') in ('true','false') else 'unknown')
                           for n in checkable)
    # A scroll target must contain the actual visible checkable rows and
    # retain its system list class/resource identity and exact geometry.
    relevant = [n for n in visible if n.get('checkable') == 'true']
    scrollables = [n for n in visible if n.get('scrollable') == 'true']
    views = []
    for node in scrollables:
        cls, rid, bounds = node.get('class'), node.get('resource-id',''), ux.bounds(node)
        descendants = set(node.iter('node'))
        if (cls in LIST_CLASSES and node.get('enabled') == 'true' and relevant
                and all(r in descendants for r in relevant)
                and re.fullmatch(r'(?:android|'+re.escape(package)+r'):id/[A-Za-z0-9_]+', rid)):
            a,b,c,d = bounds
            if all(a<=ux.bounds(r)[0]<ux.bounds(r)[2]<=c and
                   b<=ux.bounds(r)[1]<ux.bounds(r)[3]<=d for r in relevant):
                views.append((cls,rid,tuple(bounds)))
    signature = tuple(sorted((n.get('class',''), n.get('checked',''), n.get('enabled',''),
                               n.get('text',''), tuple(ux.bounds(n))) for n in relevant))
    ok = [n for n in visible if 'OK' in ux.label(n).splitlines()
          and n.get('clickable') == 'true' and n.get('enabled') == 'true']
    print('[PICKER]', {'focus_package': package,
          'focus_component': component if re.fullmatch(r'[A-Za-z0-9._$/]+',component) else 'unknown',
          'checkable_by_class_checked_enabled': sorted(class_counts.items()),
          'visible_checkable': sum(n.get('checkable') == 'true' for n in visible),
          'allowed_visible_enabled_radios': len(allowed),
          'rejected_row_shape': dict(rejected),
          'valid_checked': len(checked), 'valid_unchecked': sum(o[1]=='false' for o in opts),
          'excluded_previous': sum(o[0] in excluded and o[1]=='false' for o in opts),
          'reserved': sum(bool(RESERVED.search(o[0])) for o in opts if o[1]=='false'),
          'duplicate_labels': len(opts)-len({o[0] for o in opts}),
          'eligible': len(eligible), 'scrollable': len(scrollables),
          'verified_radio_viewports': views, 'ui_dump': status, 'confirm': len(ok)}, flush=True)
    # Match the existing selector: one checked, one or more eligible rows,
    # each label uniquely identifiable, first eligible in observed tree order.
    choice = eligible[0] if len(checked) == 1 and eligible else None
    return component, choice, opts, views, ok, signature


def ordinary_transition(before, after, category, importance):
    if (category not in before or set(before) != set(after)
            or any(before[k] != after[k] for k in before if k != category)):
        return False
    old, new = before[category], after[category]
    a, b = _preference(category, old), _preference(category, new)
    tone = concrete_tone(new[0])
    def stable(line):
        return re.sub(r'\bm(?:Sound|UserLockedFields)=[^,}]+', '', line)
    return (a is not None and b is not None and b == a | 0x20
            and bool(tone) and tone != concrete_tone(old[0])
            and old[1:3] == new[1:3] == (importance, 'false')
            and stable(old[3]) == stable(new[3]))


def select(ux, wait_until, title, category, importance, excluded, expected):
    before = ux.preferences()
    if (before != expected or category not in before or before[category][1:3] != (importance, 'false')
            or not ux.granted() or ux.zen() != '0'):
        raise RuntimeError('Picker category prerequisite failed')
    # Only the actual exact category title on the focused settings page.
    def page():
        focus = ux.focused_component()
        if not focus or not focus.startswith(SETTINGS+'/'):
            return None
        labels = {part for n in ux.nodes() if n.get('package') == SETTINGS and ux.bounds(n)
                  for part in ux.label(n).splitlines()}
        known = {part.casefold() for part in labels}
        other = {f'ntfy messages ({p} priority)' for p in ('minimum','low','default','high','maximum')} - {title}
        if known & (other | {'all '+name+' notifications' for name in other}):
            return None
        for expected in (title, 'all '+title+' notifications'):
            values = [part for part in labels if part.casefold() == expected]
            if len(values) == 1:
                return values[0]
        return None
    exact_title = wait_until(page, 'exact ordinary category title')
    _scroll_action(ux, 'Sound', SETTINGS, exact_title, wait_until)
    if not page() or ux.preferences() != before or not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Settings page or preferences changed before Sound tap')
    sounds = ux.candidates('Sound', package=SETTINGS)
    if (len(sounds) != 1 or sounds[0].get('enabled') != 'true'
            or not ux.focused_component() or not ux.focused_component().startswith(SETTINGS+'/')):
        raise RuntimeError('Unique enabled native Sound no longer observed')
    ux.tap(sounds[0])

    # First attempt is the exact existing 20-second non-scrolling predicate.
    samples, component = 0, None
    def read_old():
        nonlocal samples, component
        state = observe(ux, excluded)
        if not state:
            if samples:
                raise RuntimeError('Previously observed picker became unavailable; inconclusive')
            return None
        if component and state[0] != component:
            raise RuntimeError('Picker focus changed; inconclusive')
        component = state[0]
        if not state[1]:
            samples += 1
        return state if state[1] else None
    reproduced = False
    try:
        state = wait_until(read_old, 'old visible picker predicate', 20)
        print('[PICKER] original predicate observed', flush=True)
    except RuntimeError as err:
        if str(err) != 'Not observed: old visible picker predicate':
            raise
        if samples < 2:
            raise RuntimeError('Insufficient actual false picker observations; inconclusive')
        # Re-observe rather than using a snapshot from before the timeout.
        state = observe(ux, excluded)
        if not state or state[0] != component or state[1]:
            raise RuntimeError('Steady original false picker predicate not established')
        reproduced = True
        print('[PICKER] original predicate timed out on actual focused observations:', samples, flush=True)
        if not excluded:
            raise RuntimeError('First picker failed too; second-specific diagnosis inconclusive')
        if len(state[3]) != 1 or len(state[4]) != 1:
            raise RuntimeError('Unique radio-containing picker viewport/confirmation unavailable')
        view = state[3][0]
        for direction in (1, -1, -1):
            # Fresh verified geometry and exact page immediately before swipe.
            state = observe(ux, excluded)
            if (not state or state[0] != component or state[3] != [view] or len(state[4]) != 1
                    or ux.preferences() != before or not ux.granted() or ux.zen() != '0'
                    or ux.focused_component() != component):
                raise RuntimeError('Picker page or preconditions changed; inconclusive')
            if state[1]:
                raise RuntimeError('Old predicate became true without verified swipe; inconclusive')
            signature = state[5]
            a,b,c,d = view[2]
            x,top,bottom = (a+c)//2, b+(d-b)//4, b+3*(d-b)//4
            start,end = (bottom,top) if direction == 1 else (top,bottom)
            ux.adb('shell','input','swipe',str(x),str(start),str(x),str(end),'400')
            def changed_layout():
                candidate = observe(ux, excluded)
                if (not candidate or candidate[0] != component or candidate[3] != [view]
                        or len(candidate[4]) != 1):
                    raise RuntimeError('Picker identity changed after scroll; inconclusive')
                return candidate if candidate[1] and candidate[5] != signature else None
            try:
                state = wait_until(changed_layout, 'changed eligible picker viewport', 8)
            except RuntimeError as err:
                if str(err) != 'Not observed: changed eligible picker viewport':
                    raise
                continue
            print('[PICKER] old predicate became true after confirmed viewport scroll', flush=True)
            break
        else:
            raise RuntimeError('Old predicate remains false after bounded observation; inconclusive')
    # Re-observe exact row and selected state before tapping (no stale nodes).
    previous_label = state[1][0]
    state = observe(ux, excluded)
    if not state or state[0] != component or not state[1] or state[1][0] != previous_label:
        raise RuntimeError('Previously observed unique tone selection changed')
    _, choice, _, _, ok, _ = state
    if (len(ok) != 1 or ux.preferences() != before or not ux.granted() or ux.zen() != '0'
            or ux.focused_component() != component):
        raise RuntimeError('Unique actual tone action not established')
    label, _, row = choice
    ux.tap(row)
    def selected():
        state = observe(ux, excluded)
        if not state or state[0] != component or len(state[4]) != 1:
            return None
        return state[4][0] if [o[0] for o in state[2] if o[1]=='true'] == [label] else None
    ux.tap(wait_until(selected, 'actual selected radio and unique confirmation', 15))
    after = wait_until(lambda: (p if ordinary_transition(before, p := ux.preferences(),
                                                         category, importance) else None),
                       'actual target-only concrete tone change')
    if not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Permission or DND changed')
    # #39 opened system categories via the OS intent on v275; it may not
    # expose the later NTF-UX-04 Flutter menu. Return to the exact app activity.
    if not ux.focused_component() or not ux.focused_component().startswith(SETTINGS+'/'):
        raise RuntimeError('Expected native category after confirmed picker')
    ux.back()
    ux.adb('shell','am','start','-W','-n',ux.activity)
    wait_until(lambda: ux.focused_component() and ux.focused_component().startswith(APP+'/'),
               'actual predecessor app foreground')
    if ux.preferences() != after or not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Predecessor tone changed after return')
    print('[PICKER] actual target-only concrete tone retained', flush=True)
    return label, reproduced, after


def picker_diagnostic(ux, wait_until):
    # Record actual disposable system identity; English labels are expected.
    props = {key:ux.adb('shell','getprop',key).strip() for key in
             ('ro.build.version.sdk','ro.product.cpu.abi','ro.build.fingerprint',
              'ro.product.locale','persist.sys.locale')}
    language = props['persist.sys.locale'] or props['ro.product.locale']
    if (props['ro.build.version.sdk'] != '33' or props['ro.product.cpu.abi'] != 'x86_64'
            or language.replace('_','-') != 'en-US'
            or not re.fullmatch(r'[A-Za-z0-9._:/-]+', props['ro.build.fingerprint'])):
        raise RuntimeError('Expected API33 x86_64 English emulator identity not established')
    print('[PICKER] disposable system:', props, flush=True)
    # Existing real bridge fixture: group DM gives p3, 1:1 DM gives p4.
    ux.real_notice(3,3)
    ux.real_notice(2,4)
    before = ux.preferences()
    excluded = set()
    outcomes = []
    expected = before
    for title,category,importance in CATEGORIES:
        if ux.preferences() != expected or not ux.granted() or ux.zen() != '0':
            raise RuntimeError('Previously observed preferences changed before next category')
        ux.adb('shell','am','start','-W','-a','android.settings.CHANNEL_NOTIFICATION_SETTINGS',
               '--es','android.provider.extra.APP_PACKAGE',APP,
               '--es','android.provider.extra.CHANNEL_ID',category)
        label, reproduced, expected = select(ux, wait_until, title, category, importance, excluded, expected)
        excluded.add(label)
        outcomes.append(reproduced)
    final = ux.preferences()
    a,b = (concrete_tone(final[c[1]][0]) for c in CATEGORIES)
    peers = {c[1] for c in CATEGORIES}
    if final != expected or not a or not b or a == b or set(before)!=set(final) or any(
            before[k]!=final[k] for k in before if k not in peers):
        raise RuntimeError('Two distinct retained tones with unchanged peers not established')
    print('[PICKER] distinct real predecessor tone URIs retained; not physical audibility', flush=True)
    print('[PICKER] original false first/second:', outcomes, flush=True)
    if outcomes != [False, True]:
        raise RuntimeError('Second-picker original failure was not reproduced; diagnosis inconclusive')
    print('[PICKER] second old predicate reproduced and resolved through bounded scroll; predecessor diagnosis only', flush=True)
