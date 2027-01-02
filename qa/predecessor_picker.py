"""One disposable API33 predecessor picker probe, not feature acceptance.

Compares the original clickable-ancestor predicate with the shared narrow
row probe against two ordinary categories on the verified released APK. No shell writes to sound or app preferences.
Only allowlisted structural counts are emitted, never text, URI or identities.
"""
import re

from personal_sound_routing import APP, _scroll_action
from native_tone_picker import SETTINGS, SYSTEM_COMPONENT, observe, choose_tone
from personal_sound_evidence import concrete_tone, _preference

CATEGORIES = (('ntfy messages (default priority)', 'ntf-message-3', 3),
              ('ntfy messages (high priority)', 'ntf-message-4', 4))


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

    label, reproduced = choose_tone(ux, wait_until, excluded, before)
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


def picker_diagnostic(ux, wait_until, *, observe_default=None):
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
    if observe_default is not None:
        observe_default(before)
        if ux.preferences()!=before:
            raise RuntimeError('Audio observation changed ordinary preferences')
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
    return final
