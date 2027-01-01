"""One disposable API33 predecessor picker probe, not feature acceptance.

Compares the unchanged routing selector with a narrow row probe against
two ordinary categories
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
SYSTEM_COMPONENT = 'com.android.soundpicker/com.android.soundpicker.RingtonePickerActivity'
SYSTEM_LIST = 'android:id/select_dialog_listview'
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
    view_nodes = []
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
                view_nodes.append(node)
    ok = [n for n in visible if 'OK' in ux.label(n).splitlines()
          and n.get('clickable') == 'true' and n.get('enabled') == 'true']
    old_choice = eligible[0] if len(checked) == 1 and eligible else None
    direct = []
    # Only the exact system activity and radio list measured in #10. Do not
    # broaden the product selector or accept arbitrary nonclickable labels.
    if component == SYSTEM_COMPONENT and len(views) == 1 and len(ok) == 1:
        cls, rid, _ = views[0]
        if (cls == 'android.widget.ListView' and rid == SYSTEM_LIST
                and ok[0] not in set(view_nodes[0].iter('node'))
                and len(checkable) == len(relevant)
                and all(r.get('class') == 'android.widget.CheckedTextView'
                        and r.get('enabled') == 'true'
                        and r.get('checked') in ('true','false')
                        and r.get('text','').strip()
                        and r.get('scrollable') != 'true'
                        and sum(n.get('checkable') == 'true' for n in r.iter('node')) == 1
                        and {n.get('text','').strip() for n in r.iter('node')
                             if n.get('text','').strip()} == {r.get('text').strip()}
                        and not any(n.get('clickable') == 'true' for n in r.iter('node') if n is not r)
                        for r in relevant)):
            # Disjoint in-list hit targets, not a clickable container or
            # synthesized coordinates. The actual checked radio is required.
            rectangles = [ux.bounds(r) for r in relevant]
            def overlaps(a,b):
                return a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3]
            if not any(overlaps(a,b) for i,a in enumerate(rectangles)
                       for b in rectangles[i+1:]+[ux.bounds(ok[0])]):
                direct = [(r.get('text').strip(),r.get('checked'),r) for r in relevant]
    direct_eligible = [o for o in direct if o[1] == 'false' and o[0] not in excluded
                       and not RESERVED.search(o[0]) and sum(x[0] == o[0] for x in direct) == 1]
    direct_checked = [o for o in direct if o[1]=='true']
    direct_choice = (direct_eligible[0] if len(direct_checked)==1 and direct_eligible
                     and sum(x[0]==direct_checked[0][0] for x in direct)==1 else None)
    # The old predicate stays intact for differential observations.
    def no_clickable_ancestor(row):
        while row is not None and row.get('clickable') != 'true':
            row = parents.get(row)
        return row is None
    direct_resolves = bool(not old_choice and direct_choice
                           and no_clickable_ancestor(direct_choice[2]))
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
          'verified_radio_viewports': views, 'ui_dump': status, 'confirm': len(ok),
          'direct_rows': len(direct), 'direct_checked': len(direct_checked),
          'direct_eligible': len(direct_eligible), 'direct_resolves_old_shape': direct_resolves}, flush=True)
    if component == SYSTEM_COMPONENT:
        return component, direct_choice, direct, views, ok, old_choice, direct_resolves
    # Other picker identities are observed only; the probe never taps them.
    return component, old_choice, opts, views, ok, old_choice, False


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

    # Bounded observation on the same actual snapshot; change only the row
    # hit-target predicate. No blind swipe or fallback to another picker.
    def choices():
        state = observe(ux, excluded)
        if state and state[0] != SYSTEM_COMPONENT:
            raise RuntimeError('Unexpected picker activity; inconclusive')
        return state if state and state[1] else None
    state = wait_until(choices, 'unique enabled direct checked-text tone', 20)
    label = state[1][0]
    # Require fresh identity, geometry, choice, confirm and unchanged prefs.
    if ux.preferences() != before or not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Picker preconditions changed')
    fresh = choices()
    if (not fresh or fresh[1][0] != label or fresh[3] != state[3]
            or ux.bounds(fresh[1][2]) != ux.bounds(state[1][2])
            or ux.focused_component() != SYSTEM_COMPONENT):
        raise RuntimeError('Previously observed direct tone choice changed')
    reproduced = fresh[6]
    print('[PICKER] old choice available:', bool(fresh[5]),
          'direct row resolves old shape:', reproduced, flush=True)
    view = fresh[3]
    ux.tap(fresh[1][2])
    def selected():
        state = observe(ux, excluded)
        if (not state or state[0] != SYSTEM_COMPONENT or state[3] != view
                or len(state[4]) != 1):
            return None
        return state if [o[0] for o in state[2] if o[1]=='true'] == [label] and sum(
            o[0]==label for o in state[2])==1 else None
    wait_until(selected, 'actual selected direct radio and unique confirmation', 15)
    if ux.preferences() != before or not ux.granted() or ux.zen() != '0':
        raise RuntimeError('Preferences changed before picker confirmation')
    confirmed = selected()
    if not confirmed or ux.focused_component() != SYSTEM_COMPONENT:
        raise RuntimeError('Selected radio/confirmation changed')
    ux.tap(confirmed[4][0])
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
    print('[PICKER] direct row resolves old shape first/second:', outcomes, flush=True)
    if not any(outcomes):
        raise RuntimeError('Observed selector shape failure was not resolved; diagnosis inconclusive')
    print('[PICKER] actual predecessor direct-row selection demonstrated; original #9 personal-picker cause not established', flush=True)
