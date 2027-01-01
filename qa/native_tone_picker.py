"""Common verified API33 native tone-picker seam (test harness only).

The direct CheckedTextView shape was observed on the pinned predecessor.
No product hooks, generic nonclickable targets, shell sound writes or audio claim.
"""
from collections import Counter
import re

SETTINGS = 'com.android.settings'
PICKERS = {SETTINGS, 'com.android.providers.media',
           'com.android.providers.media.module', 'com.android.soundpicker',
           'com.google.android.soundpicker'}


RADIOS = ('android.widget.RadioButton', 'android.widget.CheckedTextView')
LIST_CLASSES = {'android.widget.ListView', 'android.widget.RecyclerView',
                'androidx.recyclerview.widget.RecyclerView', 'android.widget.ScrollView'}
SYSTEM_COMPONENT = 'com.android.soundpicker/com.android.soundpicker.RingtonePickerActivity'
SYSTEM_LIST = 'android:id/select_dialog_listview'
RESERVED = re.compile(r'default|none|silent|add notification', re.I)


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


def choose_tone(ux, wait_until, excluded, before):
    """Select and confirm one actual concrete candidate; caller verifies URI transition."""
    # The observed API33 shape is verified on each fresh snapshot.
    # No blind swipe or fallback to another picker.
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
            or ux.focused_component() != SYSTEM_COMPONENT
            or ux.preferences() != before or not ux.granted() or ux.zen() != '0'):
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
    if (not confirmed or ux.focused_component() != SYSTEM_COMPONENT
            or ux.preferences() != before or not ux.granted() or ux.zen() != '0'):
        raise RuntimeError('Selected radio/confirmation changed')
    ux.tap(confirmed[4][0])
    return label, reproduced
