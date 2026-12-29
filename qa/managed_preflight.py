#!/usr/bin/env python3
"""Exercise the exact synthetic managed TLS server and bridge before APK build."""
import base64
import json
from pathlib import Path
import ssl
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

# Never emit the ephemeral topic or URL in a traceback.
sys.excepthook = lambda typ, value, tb: print(
    f"Managed preflight failed: {typ.__name__} at line {traceback.extract_tb(tb)[-1].lineno}",
    file=sys.stderr)

fixture, certdir = map(Path, sys.argv[1:3])
negative_enrollment = len(sys.argv)==4 and sys.argv[3]=='--negative-enrollment'
assert len(sys.argv)==3 or negative_enrollment
raw = json.loads(fixture.read_text())
realms={101:'https://127.0.0.1:18765',102:'https://127.0.0.1:18768'}
endpoints={101:'https://127.0.0.1:18766',102:'https://127.0.0.1:18766/other'}
bots={101:77,102:88}
control='http://127.0.0.1:18767'
realm=realms[101]
context = ssl.create_default_context(cafile=str(certdir / 'ca.pem'))
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))


def request(url, *, auth=None, form=None, body=None, status=200):
    headers = {}
    if auth is not None:
        headers['Authorization'] = auth
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
    if body is not None:
        data = json.dumps(body).encode()
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with opener.open(req, timeout=10) as response:
            assert response.status == status
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code != status:
            print('Unexpected synthetic HTTP status:', error.code, flush=True)
            raise AssertionError('Unexpected synthetic HTTP status') from None
        return json.load(error)


def history(auth, uid):
    query = urllib.parse.urlencode({'narrow':json.dumps([{'operator':'dm','operand':[bots[uid],uid]}]),
        'anchor':'newest','num_before':100,'num_after':0,'apply_markdown':'false'})
    return request(realms[uid] + '/api/v1/messages?' + query, auth=auth)['messages']


def check_negative_enrollment():
    realm,ntfy=realms[102],endpoints[102]
    seeded=request(control+'/seed-invalid-enrollment',body={})['count']
    assert seeded>=20
    login=next(a['login'] for a in raw['accounts'] if a['login']['user_id']==102)
    auth='Basic '+base64.b64encode((login['email']+':'+login['api_key']).encode()).decode()
    returned=request(realm+'/api/v1/fetch_api_key',form={'username':login['email'],'password':'qa-login-only'})
    assert returned['user_id']==102
    before=history(auth,102)
    # Group messages do not belong to the requested direct bot conversation.
    assert len(before)==seeded-3 and all({u['id'] for u in m['display_recipient']}=={88,102} for m in before)
    assert all(a['id']<b['id'] for a,b in zip(before,before[1:]))
    assert any(m['sender_id']==102 for m in before) and any(m['content']=='http://wrong.invalid' for m in before)
    request(realm+'/api/v1/messages',auth=auth,form={'type':'direct','to':json.dumps([88,102]),'content':'Подключить уведомления pulse'})
    state=request(control+'/stats')
    assert state['posts']['102']==1 and state['subscriptions']['102']==0 and state['history_count']['102']==seeded+1
    assert history(auth,102)[-1]['sender_id']==102
    assert request(control+'/release-enrollment',body={})=={'ok':True,'count':seeded+4}
    after=history(auth,102)
    assert len(after)==len(before)+4 and all(a['id']<b['id'] for a,b in zip(after,after[1:]))
    assert all(m['sender_id']==88 for m in after[-3:]) and after[-2]['content']==ntfy
    print('Synthetic invalid enrollment history and held exact bridge reply wire PASS (not device rejection evidence)',flush=True)


with (fixture.parent / ('negative-enrollment-preflight.log' if negative_enrollment else 'managed-preflight.log')).open('w') as log:
    server = subprocess.Popen([sys.executable, str(Path(__file__).with_name('managed_server.py')),
        str(fixture), str(certdir/'ca.pem'), str(certdir/'server.pem'), str(certdir/'server.key')],
        stdout=log, stderr=subprocess.STDOUT)
    try:
        for i in range(30):
            if server.poll() is not None:
                raise RuntimeError('Synthetic managed server exited during startup')
            try:
                state = request(control+'/stats')
                if state['history_count'] == {'101':3, '102':0}:
                    break
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(1)
        else:
            raise RuntimeError('Synthetic managed server startup or bridge history not confirmed')
        if negative_enrollment:
            check_negative_enrollment()
            sys.exit(0)
        assert request(realm+'/api/v1/server_settings')['result'] == 'success'
        request(realm+'/api/v1/register', auth='Basic invalid', form={},status=401)
        for account in raw['accounts']:
            login = account['login']; uid = login['user_id']
            realm,ntfy=realms[uid],endpoints[uid]
            returned = request(realm+'/api/v1/fetch_api_key', form={'username':login['email'],'password':'qa-login-only'})
            assert returned['user_id'] == uid and returned['api_key'] == login['api_key']
            auth = 'Basic '+base64.b64encode((login['email']+':'+login['api_key']).encode()).decode()
            register = request(realm+'/api/v1/register', auth=auth, form={})
            assert register['unread_msgs']['count'] == 2
            other=101 if uid==102 else 102
            request(realms[other]+'/api/v1/register',auth=auth,form={},status=401)
            directory=register['realm_users']
            self_user=next(u for u in directory if u['user_id']==uid)
            assert self_user['role'] in (100,200,300,400)
            eligible=[u['user_id'] for u in directory if u['full_name']=='ntfy4zulip'
                      and u['is_active'] and u['is_bot'] and not u.get('is_system_bot',False)
                      and u['bot_type']==1 and u['user_id']!=uid]
            assert eligible==[bots[uid]]
            # Actual TLS routes for the new user-visible search/forward flows.
            topics=request(realm+'/api/v1/users/me/42/topics',auth=auth)['topics']
            assert {t['name'] for t in topics}=={'qa-topic','Темa QA',''}
            assert next(t['max_id'] for t in topics if t['name']=='qa-topic')==uid*100+11
            request(realm+'/api/v1/users/me/4242/topics',auth=auth,status=404)
            raw_message=request(realm+f'/api/v1/messages/{uid*100+1}?apply_markdown=false',auth=auth)['message']
            assert raw_message['content']==f'QA channel {uid}' and raw_message['content_type']=='text/x-markdown'
            request(realms[other]+f'/api/v1/messages/{uid*100+1}?apply_markdown=false',auth=auth,status=401)
            request(realm+'/api/v1/messages/999999',auth=auth,status=404)
            request(control+'/ux-raw',body={'user':uid,'deny':True})
            try:
                request(realm+f'/api/v1/messages/{uid*100+1}?apply_markdown=false',auth=auth,status=403)
            finally:
                request(control+'/ux-raw',body={'user':uid,'deny':False})
            rows = history(auth,uid)
            if uid == 102:
                assert not rows
                request(realm+'/api/v1/messages',auth=auth,form={'type':'direct','to':json.dumps([bots[uid],uid]),'content':'Подключить уведомления pulse'})
                rows = history(auth,uid)
                assert len(rows)==4 and rows[0]['sender_id']==uid
            else:
                assert len(rows)==3
            triple = rows[-3:]
            assert all(m['sender_id']==bots[uid] and {u['id'] for u in m['display_recipient']}=={bots[uid],uid} for m in triple)
            assert triple[1]['content']==ntfy
            topic = triple[2]['content']
            request(endpoints[other]+'/'+topic+'/json?since=none',status=404)
            with opener.open(ntfy+'/'+topic+'/json?since=none',timeout=10) as stream:
                assert json.loads(stream.readline())['event']=='open'
                for kind in range(1,6):
                    result = request(control+'/publish',body={'user':uid,'kind':kind})
                    assert result['sent']==1 and result['failed']==0
                    event = json.loads(stream.readline())
                    assert event['event']=='message' and event['topic']==topic and event['id']==result['event_id']
                    assert event['message']==f'**QA Sender:** QA bridge {uid} {kind}'
                    expected_narrow = {1:'channel/42-qa-channel/topic/qa-topic',
                        2:f'dm/{uid},103', 3:'dm/101,102,103-group',
                        4:'channel/42-qa-channel/topic/.D0.A2.D0.B5.D0.BCa.20QA',
                        5:'channel/42-qa-channel/topic/'}[kind]
                    assert event['click'] == realm+'/#narrow/'+expected_narrow+'/near/'+str(result['message_id'])
                    assert event['priority']==({1:2,2:4,3:3,4:2,5:2}[kind])
            # Exercise the real test transport pause/cache/reconnect/replay controls
            # before building; Android recovery itself is tested on the emulator.
            previous_id=event['id']
            with opener.open(ntfy+'/'+topic+'/json?since=none',timeout=10) as stream:
                assert json.loads(stream.readline())['event']=='open'
                request(control+'/stream-control',body={'user':uid,'pause':True})
                assert not stream.readline()
            try:
                result=request(control+'/publish',body={'user':uid,'kind':1})
                assert result['sent']==1 and result['failed']==0
                request(ntfy+'/'+topic+'/json?since='+previous_id,status=503)
            finally:
                request(control+'/stream-control',body={'user':uid,'pause':False})
            with opener.open(ntfy+'/'+topic+'/json?since='+previous_id,timeout=10) as stream:
                assert json.loads(stream.readline())['event']=='open'
                recovered=json.loads(stream.readline())
                assert recovered['id']==result['event_id']
                assert request(control+'/replay',body={'user':uid,'event_id':recovered['id']})['ok']
                assert json.loads(stream.readline())==recovered
            last_id=recovered['id']
            with opener.open(ntfy+'/'+topic+'/json?since=none',timeout=10) as stream:
                assert json.loads(stream.readline())['event']=='open'
                for case in ('absent','wrong','wrong-account','malformed','deleted','inaccessible'):
                    response=request(control+'/negative',body={'user':uid,'case':case})
                    event=json.loads(stream.readline())
                    assert response['sent'] and event['id']==response['event_id']
                    assert event['message']==f'QA negative {case}'
                    assert ('click' in event)==(case!='absent')
                    if case=='wrong': assert event['click'].startswith('https://wrong.invalid/')
                    if case in {'deleted','inaccessible'}:
                        assert event['click'].endswith('/near/'+str(response['message_id']))
                        q=urllib.parse.urlencode({'narrow':json.dumps([{'operator':'channel','operand':42 if case=='deleted' else 4242},{'operator':'topic','operand':'qa-topic'}]),
                            'anchor':response['message_id'],'num_before':20,'num_after':20})
                        read=request(realm+'/api/v1/messages?'+q,auth=auth,status=200 if case=='deleted' else 400)
                        if case=='deleted': assert not read['found_anchor'] and len(read['messages'])==2
                        else: assert read['result']=='error'
                last_id=event['id']
                request(control+'/stream-control',body={'user':uid,'pause':True})
                assert not stream.readline()
            try:
                dropped=request(control+'/publish',body={'user':uid,'kind':1,'cache':False})
                assert dropped['sent']==1 and dropped['event_id']
            finally:
                request(control+'/stream-control',body={'user':uid,'pause':False})
            sentinel=request(control+'/publish',body={'user':uid,'kind':2})
            with opener.open(ntfy+'/'+topic+'/json?since='+last_id,timeout=10) as stream:
                assert json.loads(stream.readline())['event']=='open'
                assert json.loads(stream.readline())['id']==sentinel['event_id']
            print('Synthetic negative click and unavailable cache wire fixtures PASS for account',uid,flush=True)
            print('Synthetic managed exact bridge and TLS fixture preflight PASS for account',uid,flush=True)
        assert request(control+'/stats')['posts']=={'101':0,'102':1}
        # Exercise only on this disposable preflight server, after legacy counts.
        a=raw['accounts'][1]; login=a['login']
        auth='Basic '+base64.b64encode((login['email']+':'+login['api_key']).encode()).decode()
        quote='@_**QA Sender|103** [said](https://127.0.0.1:18768/#narrow/channel/42-qa-channel/topic/qa-topic/near/10201):\n```quote\nQA channel 102\n```'
        request(realms[102]+'/api/v1/messages',auth=auth,status=400,form={'type':'direct','to':'[103]',
                     'content':quote+' unsolicited extra'})
        request(realms[101]+'/api/v1/messages',auth=auth,status=401,form={'type':'direct','to':'[103]','content':quote})
        sent=request(realms[102]+'/api/v1/messages',auth=auth,form={'type':'direct','to':'[103]',
                     'content':quote,'local_id':'qa-local-forward'})
        events=request(realms[102]+'/api/v1/events?last_event_id=-1',auth=auth)['events']
        assert len(events)==1 and events[0]['message']['id']==sent['id'] and events[0]['local_message_id']=='qa-local-forward'
        assert request(control+'/stats')['forward_posts']=={'101':[],'102':['dm']}
        print('Actual synthetic forwarding POST/event acknowledgement wire PASS (not device evidence)',flush=True)
        audit=request(control+'/audit')
        assert all(audit[k] for k in ('topics','clicks','previews','credentials'))
        print('Managed two-account raw history/request/bridge/TLS preflight PASS (not device evidence)',flush=True)
    finally:
        server.terminate()
        try: server.wait(timeout=10)
        except subprocess.TimeoutExpired: server.kill(); server.wait(timeout=5)
