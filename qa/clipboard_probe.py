"""Exact clipboard proof; standard native Paste, never report text in args/logs."""
import hashlib
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

PACKAGE = 'io.github.abr797.pulse.qa.clipboard'
ACTIVITY = PACKAGE + '/.ProbeActivity'
SENTINEL = 'QA stale clipboard\nsecond line'
MODES = {'self-test': 'QA CLIPBOARD SELF TEST PASS',
         'seed': 'QA CLIPBOARD SEEDED', 'clear': 'QA CLIPBOARD CLEARED'}


def stream_nodes(adb):
    """Stream UI XML into memory; no report-bearing dump file."""
    try:
        raw = adb('exec-out', 'uiautomator', 'dump', '/dev/stdout', timeout=25)
        start, end = raw.find('<?xml'), raw.rfind('</hierarchy>')
        if start < 0 or end < start:
            return []
        return list(ET.fromstring(raw[start:end+len('</hierarchy>')]).iter('node'))
    except (subprocess.SubprocessError, ET.ParseError):
        return []


def matches_report(report, digest):
    return (bool(report) and report != SENTINEL and
            hashlib.sha256(report.encode('utf-8')).hexdigest() == digest)


def probe_action(adb, mode):
    if mode not in (*MODES, 'paste'):
        raise ValueError('Unexpected clipboard probe action')
    adb('shell','am','force-stop',PACKAGE)
    adb('shell','am','start','-W','-n',ACTIVITY,'--es','mode',mode)
    deadline=time.monotonic()+45
    while time.monotonic()<deadline:
        values={n.get('text','') for n in stream_nodes(adb) if n.get('package')==PACKAGE}
        if 'QA CLIPBOARD FAILED' in values:
            raise RuntimeError('Native clipboard probe failed')
        if mode in MODES and MODES[mode] in values:
            return True
        matches=[re.fullmatch(r'QA CLIPBOARD PASTED ([0-9a-f]{64})',value) for value in values]
        digests={match[1] for match in matches if match}
        if mode=='paste' and len(digests)==1:
            return next(iter(digests))
        time.sleep(1)
    raise RuntimeError('Native clipboard probe result not observed')


if __name__=='__main__':
    serial=sys.argv[1]
    if serial not in ('emulator-5558','emulator-5560'):
        raise SystemExit('Not a QA serial')
    def adb(*args,timeout=30):
        return subprocess.check_output(['adb','-s',serial,*args],text=True,
                                       stderr=subprocess.STDOUT,timeout=timeout)
    if adb('shell','getprop','ro.kernel.qemu').strip()!='1' or adb('shell','getprop','ro.build.version.sdk').strip()!='33':
        raise SystemExit('Not disposable API33 emulator')
    probe_action(adb,'self-test')
    print('Native standard Copy/Paste multiline literal and clipboard cleanup PASS')
