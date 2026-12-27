#!/usr/bin/env python3
"""Draft device-level managed enrollment and actual notification taps.

Uses the strict baseline QA UI primitives. No test-only application hooks.
"""
import argparse
import json
from pathlib import Path
import runpy
import sys
import tempfile
import time
import urllib.request

CONTROL = 'http://127.0.0.1:18767'
REALM = 'https://127.0.0.1:18765'


def control(path, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(CONTROL + path, data=body,
        headers={'Content-Type':'application/json'})
    with opener.open(request,timeout=10) as response:
        return json.load(response)


def wait_state(predicate, label, timeout=90):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        state=control('/stats')
        if predicate(state):
            print('Observed:', label, flush=True)
            return state
        time.sleep(2)
    raise RuntimeError('Not observed: '+label)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture',type=Path)
    parser.add_argument('baseline_script',type=Path)
    parser.add_argument('--serial',default='emulator-5558')
    args=parser.parse_args()
    accounts=json.loads(args.fixture.read_text())['accounts']
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'baseline-view.json'
        path.write_text(json.dumps({'login':accounts[0]['login']}))
        argv=sys.argv
        sys.argv=[str(args.baseline_script),'test',str(path)]
        try: exports=runpy.run_path(str(args.baseline_script))
        finally: sys.argv=argv
    g=exports['smoke'].__globals__
    g['SERIAL']=args.serial
    adb, visible, button, tap, field, wait_for, label=(g[x] for x in ('adb','visible','button','tap','field','wait_for','label'))

    def login(account):
        g['EMAIL']=account['login']['email']; g['data']={'login':account['login']}
        tap(button('Add an account'))
        url=wait_for(lambda n:n.get('package')=='com.zulipmobile' and n.get('class')=='android.widget.EditText','managed realm URL')
        tap(url); adb('shell','input','text',REALM)
        tap(button('Continue'))
        field(0,'username',g['EMAIL']); field(1,'password',g['PASSWORD'])
        tap(button('Log in')); visible('Inbox',90)

    def chooser():
        tap(button('Menu')); tap(button('Switch account')); visible('Choose account')

    def publish(uid, kind):
        response=control('/publish',{'user':uid,'kind':kind})
        if response['sent']!=1 or response['failed']!=0:
            raise RuntimeError('Expected one exact bridge publication')
        print(f'Observed bridge publication account={uid}, case={kind}',flush=True)

    def tap_notification(uid, kind, expected):
        # Open the genuine Android notification shade and tap its visible content.
        adb('shell','cmd','statusbar','expand-notifications')
        marker=f'QA bridge {uid} {kind}'
        try:
            node=wait_for(lambda n:n.get('package')=='com.android.systemui' and marker in label(n),
                          f'synthetic system notification account={uid} case={kind}',45)
            tap(node)
            visible(expected,90)
        finally:
            adb('shell','cmd','statusbar','collapse')

    adb('shell','am','start','-W','-n',g['APP'])
    visible('Choose account',90)
    login(accounts[0])
    wait_state(lambda s:s['logins']['101']>=1 and s['active']['101']>=1 and s['posts']['101']==0,
               'first account uses real bot history without new DM')
    chooser(); login(accounts[1])
    wait_state(lambda s:s['logins']['102']>=1 and s['active']['102']>=1 and s['posts']['102']==1 and s['history_count']['102']==4,
               'second account requests once and subscribes after real bridge triple')
    # Distinct accounts, real bridge link generation and native notification tap.
    for uid,kind,expected in [(101,1,'QA channel 101'),(102,2,'QA DM 102'),(101,3,'QA group 101'),(102,4,'QA Unicode 102'),(101,5,'QA empty 101')]:
        publish(uid,kind)
        tap_notification(uid,kind,expected)
    # Reopen normally after force-stop; both stored enrollments must restore
    # without any repeated enrollment request. This is not a cold tap test.
    before=control('/stats')
    adb('shell','am','force-stop','com.zulipmobile')
    adb('shell','am','start','-W','-n',g['APP'])
    wait_state(lambda s: all(s['subscriptions'][uid]>before['subscriptions'][uid] for uid in ('101','102'))
               and s['posts']=={'101':0,'102':1},'both subscriptions restore without enrollment DM',120)
    print('Managed two-account enrollment and bridge notification tap smoke PASS',flush=True)
    print('Remaining scenarios require separate evidence: permission flow, real locked-screen, network recovery/dedup, cold tap, logout and negative paths.',flush=True)


if __name__=='__main__':
    main()
