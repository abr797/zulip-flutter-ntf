"""Build/verify the independent debug-signed native QA fault helper.

Pre-sign diagnostic on the verified public predecessor only, on the same
isolated native preflight AVD. Reuses the existing SDK debug keystore from
the approved native test variant; never generates or uses a permanent key.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from personal_sound_missing import (APP, PROBE_PACKAGE, PROBE_CATEGORY, PEER_CATEGORY,
    run_fault, deleted_only)
from ux_device import channel_preferences, wait_until

PREDECESSOR='d835102a96c12d3d6d04473eca9557c1a28c6ea6b78a589225c9d0943874dc5d'
SIGNER='edfccfdde2383cbb28b73bda1359fdcf6a9c055b140f6de9ed08f07ebb9afbe6'
PROBE_FILE='missing-category-probe.apk'
EVIDENCE='missing-category-preflight.json'


def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def capture(*args):
    try:
        return subprocess.check_output(list(map(str,args)),text=True,stderr=subprocess.STDOUT,timeout=120,
                                       env={k:v for k,v in os.environ.items() if not k.startswith('PULSE_KEYSTORE_')})
    except subprocess.SubprocessError:
        raise RuntimeError('Native QA helper SDK command failed') from None


def signer(apksigner,apk):
    report=capture(apksigner,'verify','--print-certs',apk)
    rows=re.findall(r'(?m)^Signer #[0-9]+ certificate SHA-256 digest: ([0-9a-f]{64})\s*$',report)
    if len(rows)!=1:raise RuntimeError('Exact sole native helper signer not observed')
    return rows[0],bool(re.search(r'(?m)^Signer #1 certificate DN: .*CN=Android Debug(?:,|$)',report))


def build_probe(run,qa,sdk,jdk,debug,keystore):
    """Existing isolated test variant key only, with exact debug signer parity."""
    # The caller's inspected native debug variant is the reference signer,
    # never the permanent candidate. No key generation or secret input.
    if not keystore.is_file() or keystore.is_symlink() or keystore!=run/'home/.android/debug.keystore':
        raise RuntimeError('Existing native-test debug key unavailable')
    bt=sdk/'build-tools/36.0.0'; jar=sdk/'platforms/android-36/android.jar'
    reference,is_debug=signer(bt/'apksigner',debug)
    if reference==SIGNER or not is_debug:raise RuntimeError('Native test signer is not the independent debug signer')
    build=run/'missing-category-build'
    build.mkdir()
    apk=run/PROBE_FILE
    if apk.exists() or (run/EVIDENCE).exists():raise RuntimeError('Stale native fault helper output')
    src=qa/'missing-category-probe'
    capture(jdk/'bin/javac','-source','8','-target','8','-classpath',jar,'-d',build,src/'CategoryFault.java')
    cls=build/'io/github/abr797/pulse/qa/missing/CategoryFault.class'
    if not cls.is_file():raise RuntimeError('Expected native instrumentation class missing')
    capture(bt/'d8','--lib',jar,'--min-api','33','--output',build,cls)
    unsigned=build/'unsigned.apk'; aligned=build/'aligned.apk'
    capture(bt/'aapt2','link','-I',jar,'--manifest',src/'AndroidManifest.xml','-o',unsigned)
    capture('zip','-q','-j',unsigned,build/'classes.dex')
    capture(bt/'zipalign','-f','4',unsigned,aligned)
    capture(bt/'apksigner','sign','--ks',keystore,'--ks-key-alias','androiddebugkey',
            '--ks-pass','pass:android','--key-pass','pass:android','--out',apk,aligned)
    if signer(bt/'apksigner',apk)!=(reference,True):raise RuntimeError('Helper signer differs from actual native test signer')
    badging=capture(bt/'aapt','dump','badging',apk)
    if re.findall(r"(?m)^package: name='([^']+)'",badging)!=[PROBE_PACKAGE] or 'uses-permission:' in badging:
        raise RuntimeError('Unexpected helper package or requested permission')
    print('Exact public SDK fault-helper compilation and independent existing debug signer verified',flush=True)
    return apk,reference


def package_present(adb,name):
    return 'package:'+name in adb('shell','pm','list','packages',name).splitlines()


def installed_digest(adb,name,expected):
    rows=adb('shell','pm','path',name).splitlines()
    if len(rows)!=1 or not re.fullmatch(r'package:/data/app/[^\s]+/base\.apk',rows[0].strip()):
        raise RuntimeError('Expected single installed native package APK')
    values=adb('shell','sha256sum',rows[0].strip().removeprefix('package:')).split()
    if len(values)!=2 or values[0]!=expected:raise RuntimeError('Installed native package bytes changed')


def require_predecessor(run,sdk):
    old=run/'pulse-v30.0.275-1.apk'
    if not old.is_file() or sha(old)!=PREDECESSOR:
        raise RuntimeError('Verified public predecessor not staged before native preflight')
    bt=sdk/'build-tools/36.0.0'
    if signer(bt/'apksigner',old)!=(SIGNER,False):
        raise RuntimeError('Public predecessor signer mismatch')
    info=capture(bt/'aapt','dump','badging',old)
    if not re.search(r"(?m)^package: name='io.github.abr797.pulse' versionCode='275' versionName='30.0.275'",info) or 'application-debuggable' in info:
        raise RuntimeError('Published predecessor package/version/release mismatch')
    return old


def probe_evidence(run):
    p=run/EVIDENCE
    if not p.is_file() or p.is_symlink():raise RuntimeError('Actual native fault diagnostic not recorded')
    def unique(pairs):
        result=dict(pairs)
        if len(result)!=len(pairs):raise ValueError('Duplicate evidence key')
        return result
    try: result=json.loads(p.read_text(),object_pairs_hook=unique)
    except (ValueError,OSError): raise RuntimeError('Invalid native fault evidence') from None
    apk=run/PROBE_FILE
    if (not isinstance(result,dict) or set(result)!={'helper_sha256','predecessor_sha256','helper_signer','result'}
            or result['result']!='PASS' or result['predecessor_sha256']!=PREDECESSOR
            or not isinstance(result['helper_signer'],str) or not re.fullmatch(r'[0-9a-f]{64}',result['helper_signer']) or result['helper_signer']==SIGNER
            or not apk.is_file() or apk.is_symlink() or sha(apk)!=result['helper_sha256']):
        raise RuntimeError('Native fault diagnostic helper digest/evidence changed')
    return result['helper_sha256']


def diagnose_predecessor(run,sdk,adb,apk,helper_cert):
    """Real platform fault on v275, never Stage B or physical-audio PASS."""
    old=require_predecessor(run,sdk)
    if any(package_present(adb,p) for p in (APP,PROBE_PACKAGE,APP+'.test')):
        raise RuntimeError('Native preflight package state not clean before fault diagnostic')
    helper_sha=sha(apk)
    def prefs():return channel_preferences(adb('shell','dumpsys','notification','--noredact'))
    try:
        adb('install',old); installed_digest(adb,APP,PREDECESSOR)
        adb('install','-t',apk); installed_digest(adb,PROBE_PACKAGE,helper_sha)
        run_fault(adb,'seed-probe')
        before=wait_until(lambda:prefs(),'actual predecessor OS category preferences')
        if not {PROBE_CATEGORY,PEER_CATEGORY}<=set(before) or not all(
            before[ch][1:3]==(3,'false') and re.findall(r'\bmDeleted=([^,}]+)',before[ch][3])==['false']
            for ch in (PROBE_CATEGORY,PEER_CATEGORY)):
            raise RuntimeError('Exact two isolated predecessor probe categories not live')
        run_fault(adb,'delete-probe')
        wait_until(lambda:deleted_only(before,prefs(),PROBE_CATEGORY),
                   'real target-only predecessor OS deletion with peer unchanged')
        installed_digest(adb,APP,PREDECESSOR); installed_digest(adb,PROBE_PACKAGE,helper_sha)
    finally:
        # Even a failed or timed-out instrumentation cannot affect later cases.
        try:
            if package_present(adb,APP):adb('shell','am','force-stop',APP)
        finally:
            try:
                if package_present(adb,PROBE_PACKAGE):adb('uninstall',PROBE_PACKAGE)
                if package_present(adb,PROBE_PACKAGE):raise RuntimeError('Fault helper removal not observed')
            finally:
                if package_present(adb,APP):adb('uninstall',APP)
                if package_present(adb,APP):raise RuntimeError('Diagnostic app removal not observed')
    if sha(apk)!=helper_sha or sha(old)!=PREDECESSOR:raise RuntimeError('Diagnostic exact file integrity changed')
    result={'result':'PASS','helper_sha256':helper_sha,'helper_signer':helper_cert,'predecessor_sha256':PREDECESSOR}
    (run/EVIDENCE).write_text(json.dumps(result,sort_keys=True)+'\n')
    print('Actual API33 different-signer non-debug predecessor instrumentation/deletion PASS; candidate QA NOT RUN',flush=True)
