"""Exact result identities required from Gradle's new personal sound JVM tests."""
REQUIRED_PERSONAL_SOUND_TESTS = {
    'TEST-com.zulip.flutter.ntf.NtfChannelClickTest': (
        'sharedBridgeAndTapContract', 'boundedAndMissingMetadata'),
    'TEST-com.zulip.flutter.ntf.NtfSoundRulesTest': (
        'explicitRulesAreStableAcrossRestartAndIsolatedByLifetime',
        'capIsInstallationWideAndNeverEvicts',
        'invalidStorageOrOriginCannotSilentlyOverrideOrFallBack'),
}


def exact_personal_sound_suite(stem, suite):
    if stem not in REQUIRED_PERSONAL_SOUND_TESTS:
        return True  # Other suites keep their existing nonempty PASS guard.
    expected = REQUIRED_PERSONAL_SOUND_TESTS[stem]
    cases = suite.findall('testcase')
    return (suite.get('tests') == str(len(expected))
            and all(suite.get(status) == '0' for status in ('failures', 'errors', 'skipped'))
            and len(cases) == len(expected)
            and all(case.get('classname') == stem.removeprefix('TEST-') for case in cases)
            and sorted(case.get('name', '') for case in cases) == sorted(expected)
            and all(not any(case.find(status) is not None
                            for status in ('failure', 'error', 'skipped')) for case in cases))
