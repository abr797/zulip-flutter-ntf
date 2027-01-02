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
from personal_sound_fixture import personal_candidate

# Never emit the ephemeral topic or URL in a traceback.
sys.excepthook = lambda typ, value, tb: print(
    f"Managed preflight failed: {typ.__name__} at line {traceback.extract_tb(tb)[-1].lineno}",
    file=sys.stderr)

fixture, certdir = map(Path, sys.argv[1:3])
options=sys.argv[3:]
exact_pre_sign='--exact-pre-sign' in options
python_flags=()
if exact_pre_sign:
    options.remove('--exact-pre-sign')
    from candidate_receipt import require_isolated_python, child_python_flags
    require_isolated_python(fixture.parent)
    python_flags=child_python_flags(fixture.parent)
negative_enrollment=options==['--negative-enrollment']
personal_sounds=options==['--personal-sounds']
if options and not (negative_enrollment or personal_sounds):
    raise RuntimeError('Unexpected managed preflight options')
raw = json.loads(fixture.read_text())
assert len(raw['accounts'])==2 and {a['login']['user_id'] for a in raw['accounts']}=={101,102}
assert all((a.get('personal_sounds') is True) == personal_sounds for a in raw['accounts'])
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


def check_personal_sounds():
    # Literal expected output, independently of the options used by the real
    # bridge poller. Verify registration and every actual authenticated anchor.
    expected = {
        'first-low': (21,42,'qa-channel',2),
        'second-low': (22,43,'qa-projects',2),
        'fallback-low': (23,44,'qa-unconfigured',2),
        'first-high': (24,42,'qa-channel',4),
        'second-max': (25,43,'qa-projects',5),
        'fallback-min': (26,44,'qa-unconfigured',1),
        'fallback-default': (27,44,'qa-unconfigured',3),
        'fallback-high': (28,44,'qa-unconfigured',4),
        'fallback-max': (29,44,'qa-unconfigured',5),
        'cap-45': (30,45,'qa-zz-45',2), 'cap-46': (31,46,'qa-zz-46',2),
        'cap-47': (32,47,'qa-zz-47',2), 'cap-48': (33,48,'qa-zz-48',2),
        'cap-49': (34,49,'qa-zz-49',2), 'cap-50': (35,50,'qa-zz-50',2),
        'cap-51': (36,51,'qa-zz-51',2), 'cap-52': (37,52,'qa-zz-52',2),
        'cap-53': (38,53,'qa-zz-53',2), 'access-renamed': (39,45,'qa-zz-45',2),
    }
    names={42:'qa-channel',43:'qa-projects',44:'qa-unconfigured',
           **{channel:name for _,channel,name,_ in expected.values() if channel>=45}}
    for account in raw['accounts']:
        login=account['login']; uid=login['user_id']; other=101 if uid==102 else 102
        realm,ntfy=realms[uid],endpoints[uid]
        auth='Basic '+base64.b64encode((login['email']+':'+login['api_key']).encode()).decode()
        returned=request(realm+'/api/v1/fetch_api_key',form={'username':login['email'],'password':'qa-login-only'})
        assert returned['user_id']==uid and returned['api_key']==login['api_key']
        register=request(realm+'/api/v1/register',auth=auth,form={})
        for field in ('streams','subscriptions'):
            rows=register[field]
            assert len(rows)==12 and {row['stream_id']:row['name'] for row in rows}==names
            private=next(row for row in rows if row['stream_id']==45)
            assert private['invite_only'] is True and private['is_web_public'] is False
            assert private['history_public_to_subscribers'] is False
            for key in ('can_add_subscribers_group','can_subscribe_group'):
                assert private[key]=={'direct_members':[],'direct_subgroups':[]}
        request(realms[other]+'/api/v1/register',auth=auth,form={},status=401)
        rows=history(auth,uid)
        if uid==102:
            assert not rows
            request(realm+'/api/v1/messages',auth=auth,form={'type':'direct','to':json.dumps([bots[uid],uid]),'content':'Подключить уведомления pulse'})
            rows=history(auth,uid)
            assert len(rows)==4 and rows[0]['sender_id']==uid
        else:
            assert len(rows)==3
        triple=rows[-3:]
        assert all(m['sender_id']==bots[uid] and {u['id'] for u in m['display_recipient']}=={bots[uid],uid} for m in triple)
        assert triple[1]['content']==ntfy
        topic=triple[2]['content']
        request(endpoints[other]+'/'+topic+'/json?since=none',status=404)
        before=request(control+'/stats')['publishes']
        for invalid in ({'user':uid,'case':'wrong'}, {'user':str(uid),'case':'first-low'},
                        {'user':999,'case':'first-low'}, {'user':uid,'case':[]},
                        {'user':uid,'case':'first-low','extra':True}):
            request(control+'/personal-sound-publish',body=invalid,status=400)
        assert request(control+'/stats')['publishes']==before
        seen=set()
        with opener.open(ntfy+'/'+topic+'/json?since=none',timeout=10) as stream:
            assert json.loads(stream.readline())['event']=='open'
            for case,(offset,channel,name,priority) in expected.items():
                target=uid*100+offset
                resolved=personal_candidate(account,uid,case)
                assert resolved is not None and resolved[0]['id']==target
                response=request(control+'/personal-sound-publish',body={'user':uid,'case':case})
                assert response['sent']==1 and response['failed']==0 and response['message_id']==target
                event=json.loads(stream.readline())
                assert event['event']=='message' and event['topic']==topic and event['id']==response['event_id']
                assert event['id'] not in seen; seen.add(event['id'])
                assert event['title']==f'Zulip · #{name} · qa-sounds'
                assert event['message']==f'**QA Sender:** QA personal {uid} {case}'
                assert event['priority']==priority
                assert event['click']==f'{realm}/#narrow/channel/{channel}-{name}/topic/qa-sounds/near/{target}'
                query=urllib.parse.urlencode({'narrow':json.dumps([{'operator':'channel','operand':channel},
                    {'operator':'topic','operand':'qa-sounds'}]),'anchor':target,'num_before':20,'num_after':20})
                read=request(realm+'/api/v1/messages?'+query,auth=auth)
                anchors=[m for m in read['messages'] if m['id']==target]
                assert read['found_anchor'] and len(anchors)==1
                assert anchors[0]['stream_id']==channel and anchors[0]['subject']=='qa-sounds'
                request(realms[other]+'/api/v1/messages?'+query,auth=auth,status=401)
        after=request(control+'/stats')['publishes']
        assert after[str(uid)]==before[str(uid)]+len(expected) and after[str(other)]==before[str(other)]
        print('Personal sound fixture: nineteen exact bridge priorities and authenticated anchors PASS for account',uid,flush=True)
    state=request(control+'/stats')
    assert state['posts']=={'101':0,'102':1} and state['forward_posts']=={'101':[],'102':[]}
    # Verify the exact authenticated event family and register/read model used
    # by the access handler. This preflight has its own disposable server.
    check_access_wire()
    print('Stage B synthetic personal-sound wire PASS (not Android/device evidence)',flush=True)

def check_access_wire():
    from personal_sound_access import access_receipt, access_ack
    uid=102
    realm=realms[uid]
    login=next(a['login'] for a in raw['accounts'] if a['login']['user_id']==uid)
    auth='Basic '+base64.b64encode((login['email']+':'+login['api_key']).encode()).decode()
    peer=next(a['login'] for a in raw['accounts'] if a['login']['user_id']==101)
    peer_auth='Basic '+base64.b64encode((peer['email']+':'+peer['api_key']).encode()).decode()
    original=request(realm+'/api/v1/register',auth=auth,form={})
    peer_register=request(realms[101]+'/api/v1/register',auth=peer_auth,form={})
    subscribed=next(s for s in original['subscriptions'] if s['stream_id']==45)
    renamed={**subscribed,'name':'qa-renamed-45'}
    expected=(
        ('rename',45,{'type':'stream','op':'update','stream_id':45,'name':'qa-zz-45','property':'name','value':'qa-renamed-45'}),
        ('revoke',45,{'type':'subscription','op':'remove','subscriptions':[{'stream_id':45,'name':'qa-renamed-45'}]}),
        ('restore',45,{'type':'subscription','op':'add','subscriptions':[renamed]}),
        ('delete',45,{'type':'stream','op':'delete','stream_ids':[45]}),
        ('delete-picker',46,{'type':'stream','op':'delete','stream_ids':[46]}),
    )
    last=original['last_event_id']
    topic=history(auth,uid)[-1]['content']
    for mode,channel,event in expected:
        before=request(control+'/stats')
        for bad in ({'user':101,'mode':mode},{'user':str(uid),'mode':mode},
                    {'user':uid,'mode':'wrong'},{'user':uid,'mode':mode,'extra':True}):
            request(control+'/personal-access',body=bad,status=400)
        receipt=request(control+'/personal-access',body={'user':uid,'mode':mode})
        assert access_receipt(before,request(control+'/stats'),receipt,mode,channel)
        last+=1
        assert receipt['event_id']==last
        request(control+'/personal-access',body={'user':uid,'mode':mode},status=400)
        for bad_queue,bad_cursor in (('wrong',last),(original['queue_id'],last+1)):
            q=urllib.parse.urlencode({'queue_id':bad_queue,'last_event_id':bad_cursor})
            request(realm+'/api/v1/events?'+q,auth=auth,status=400)
        def events(cursor):
            q=urllib.parse.urlencode({'queue_id':original['queue_id'],'last_event_id':cursor})
            return request(realm+'/api/v1/events?'+q,auth=auth)['events']
        assert events(last-1)==[{'id':last,**event}]
        assert events(last)==[]
        assert access_ack(before,request(control+'/stats'),receipt,mode,channel)
        register=request(realm+'/api/v1/register',auth=auth,form={})
        assert register['last_event_id']==last
        assert request(realms[101]+'/api/v1/register',auth=peer_auth,form={})==peer_register
        if mode in ('rename','restore'):
            assert next(s for s in register['subscriptions'] if s['stream_id']==45)==renamed
            with opener.open(endpoints[uid]+'/'+topic+'/json?since=none',timeout=10) as stream:
                assert json.loads(stream.readline())['event']=='open'
                published=request(control+'/personal-sound-publish',body={'user':uid,'case':'access-renamed'})
                wire=json.loads(stream.readline())
                assert wire['id']==published['event_id'] and published['message_id']==10239
                assert wire['priority']==2 and wire['title']=='Zulip · #qa-renamed-45 · qa-sounds'
                assert wire['click']==realm+'/#narrow/channel/45-qa-renamed-45/topic/qa-sounds/near/10239'
        else:
            assert not any(s['stream_id']==channel for s in register['subscriptions'])
            assert any(s['stream_id']==channel for s in register['streams'])==(mode=='revoke')
            request(control+'/personal-sound-publish',body={'user':uid,'case':f'cap-{channel}'},status=400)
            anchor=10200+channel-15
            request(realm+f'/api/v1/messages/{anchor}',auth=auth,status=404)
            query=urllib.parse.urlencode({'narrow':json.dumps([{'operator':'channel','operand':channel}]),
                'anchor':anchor,'num_before':20,'num_after':20})
            request(realm+'/api/v1/messages?'+query,auth=auth,status=404)
            query=urllib.parse.urlencode({'anchor':anchor,'num_before':100,'num_after':100})
            assert not any(m.get('stream_id')==channel for m in request(realm+'/api/v1/messages?'+query,auth=auth)['messages'])
    print('Actual synthetic access event/ack, exact renamed bridge route, denied history and unchanged peer wire PASS (not Android/device evidence)',flush=True)



log_name = ('negative-enrollment-preflight.log' if negative_enrollment else
            'personal-sound-preflight.log' if personal_sounds else 'managed-preflight.log')
with (fixture.parent / log_name).open('w') as log:
    server = subprocess.Popen([sys.executable, *python_flags, str(Path(__file__).with_name('managed_server.py')),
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
        if personal_sounds:
            check_personal_sounds()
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
