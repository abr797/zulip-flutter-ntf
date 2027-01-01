"""NTF-UX-05 §6/7.14 required physical cases, not a release authorization.

The manifest deliberately includes cases not yet implemented. A successful
selected run is not Stage B acceptance. Device and audio results must be
from the same permanent-signed APK; this module only validates case coverage,
not the provenance of those results, signing, fresh build gates or content.
"""

# Previous #40 affected 21 logical cases; preserve its five independent
# notification subcases. The remaining affected historical cases follow.
PARENTS = {
    'ux-notifications': tuple('ux-notifications-'+n for n in
                              ('status','local-test','clipboard','category','denied-permission')),
    **{n: (n,) for n in (
        'ux-navigation','ux-dm-pins','ux-message-actions','reinstall',
        'positive-channel','positive-dm','positive-group','positive-unicode','positive-empty',
        'cold-process','cold-activity','logout','recovery','permission','dedup','audit',
        'cold-fcm','negative-wrong-account','negative-deleted','negative-inaccessible',
        # Reclassified: click resolver now affects these four negative cases;
        # cold/locked/cache routes and enrollment restoration can change lifetime.
        'negative-absent','negative-wrong','negative-malformed','negative-cross-realm',
        'locked','no-cache','catalog-replacement','catalog-outage')},
    'ordinary-categories': ('ux-personal-sounds-fallback',
                            'ux-personal-sounds-ordinary-en','ux-personal-sounds-ordinary-ru'),
    'ux-personal-sounds-routing': ('ux-personal-sounds-routing','ux-personal-sounds-local-test'),
    'personal-blocks': ('ux-personal-sounds-original-block','ux-personal-sounds-personal-block',
                        'ux-personal-sounds-missing-category','ux-personal-sounds-permission',
                        'ux-personal-sounds-dnd'),
    'personal-lifecycle': ('ux-personal-sounds-lifecycle','ux-personal-sounds-cap',
                           'ux-personal-sounds-access','ux-personal-sounds-lifetime',
                           'ux-personal-sounds-settings-failure','ux-personal-sounds-recovery'),
    # Configured rule, invalid/absent/wrong-origin/cross-realm/unsupported/test
    # fallback, now cold/background without Zulip access. Include real
    # SystemUI tap of selected personal notification and exact fresh
    # authenticated narrow/anchor read (rendered row alone is insufficient).
    'personal-resolver': ('ux-personal-sounds-cold-fallback',),
    # A URI, active notification or interception predicate is not audio.
    'personal-audio': ('personal-physical-audio',),
}

# The four earlier bot-catalog rejection suites do not enter a managed
# lifetime or deliver a message through NtfNotifications. Their bot-selection
# validation hasn't changed. All other previously omitted cases are above.
HISTORICAL_UNAFFECTED = {
    'catalog-absent': 'No eligible bot, no enrollment or receiver/category routing.',
    'catalog-ambiguous': 'Ambiguous bot refusal before enrollment/lifetime.',
    'catalog-inactive': 'Inactive bot refusal before enrollment/lifetime.',
    'catalog-human': 'Human account rejected before enrollment/lifetime.',
}

REQUIRED_CASES = tuple(case for children in PARENTS.values() for case in children)
STATUSES = ('FAIL','BLOCKED','NOT RUN','PASS')
if not REQUIRED_CASES or any(not children for children in PARENTS.values()) or len(set(REQUIRED_CASES)) != len(REQUIRED_CASES):
    raise RuntimeError('Invalid mandatory manifest')


def validate_registry(cases):
    """Refuse an incomplete, duplicate, or unexpected full acceptance registry."""
    cases = tuple(cases)
    if len(cases) != len(set(cases)):
        raise ValueError('Duplicate registered mandatory case')
    missing = set(REQUIRED_CASES)-set(cases)
    unknown = set(cases)-set(REQUIRED_CASES)
    if missing or unknown:
        raise ValueError('Incomplete mandatory registry; missing='+','.join(sorted(missing))+
                         '; unknown='+','.join(sorted(unknown)))


def summarize(rows):
    """Aggregate physical cases; absent is NOT RUN, never a partial PASS."""
    results = {}
    for case, status in rows:
        if case in results or case not in REQUIRED_CASES or status not in STATUSES:
            raise ValueError('Duplicate/unknown mandatory case or invalid status')
        results[case] = status
    return {parent: next(s for s in STATUSES if s in
                         [results.get(case,'NOT RUN') for case in children])
            for parent,children in PARENTS.items()}


def fully_passed(rows):
    """Coverage only; callers still require independent exact-candidate gates."""
    return all(status == 'PASS' for status in summarize(rows).values())
