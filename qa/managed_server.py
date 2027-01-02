#!/usr/bin/env python3
"""Disposable TLS synthetic Zulip/ntfy endpoints with exact bridge bot and poller.

No real secrets, database, network upstream, or application source modifications.
This is a synthetic API compatibility fixture, not a real Zulip/ntfy deployment.
"""
import argparse
import asyncio
import base64
import copy
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import secrets
import re
import ssl
import threading
import time

from aiohttp import web, ClientSession, TCPConnector
from ntfy4zulip.bot import EnrollmentBot
from ntfy4zulip.models import NotificationCandidate
from ntfy4zulip.ntfy import NtfyClient
from ntfy4zulip.poller import NotificationPoller
from ntfy4zulip.topics import topic_for_user
from ux_fixture import channel_topics, requested_message, forward_destination
from personal_sound_fixture import personal_candidate, personal_test_payload
from personal_sound_access_fixture import MODES, access_denied, change_access

ZULIP = {101:'https://127.0.0.1:18765',102:'https://127.0.0.1:18768'}
NTFY = {101:'https://127.0.0.1:18766',102:'https://127.0.0.1:18766/other'}
PASSWORD = 'qa-login-only'
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')


def api(**fields):
    return web.json_response({'result': 'success', 'msg': '', **fields})


def error(status=404):
    return web.json_response({'result': 'error', 'msg': 'unsupported synthetic request'}, status=status)


class Fixture:
    def __init__(self, data):
        self.data = data
        self.accounts = {a['login']['user_id']: a for a in data['accounts']}
        assert set(self.accounts) == {101, 102}
        self.secret = secrets.token_urlsafe(32)
        self.topic_ids = {topic_for_user(uid, self.secret, 'qa'):uid for uid in self.accounts}
        self.messages = {uid: [] for uid in self.accounts}
        self.posts = {uid: 0 for uid in self.accounts}
        self.forward_posts = {uid: [] for uid in self.accounts}
        self.forward_messages = {uid: [] for uid in self.accounts}
        self.deny_raw = set()
        self.post_attempts = {uid: 0 for uid in self.accounts}
        self.logins = {uid: 0 for uid in self.accounts}
        self.subscriptions = {uid: 0 for uid in self.accounts}
        self.publishes = {uid: 0 for uid in self.accounts}
        self.active_streams = {uid: set() for uid in self.accounts}
        self.ntf_history = {uid: [] for uid in self.accounts}
        self.lock = threading.Lock()
        self.next_id = 1
        self.navigation_reads = []
        self.navigation_serial = 0
        self.numeric_reads = []
        self.numeric_serial = 0
        self.paused_streams = set()
        self.since_history = {uid: [] for uid in self.accounts}
        self.last_since_event = {uid: None for uid in self.accounts}
        self.hold_enrollment = False
        self.pending_enrollment = None
        self.registers = {uid:0 for uid in self.accounts}
        self.events = {uid:[] for uid in self.accounts}
        self.catalog_ack = {uid:-1 for uid in self.accounts}
        self.catalog_paused = set()
        self.catalog_failures = {uid:0 for uid in self.accounts}
        self.catalog_successes = {uid:0 for uid in self.accounts}
        self.access_step=0
        self.access_saved=None

    def as_account(self, request):
        for uid, a in self.accounts.items():
            value = a['login']['email'] + ':' + a['login']['api_key']
            if request.headers.get('Authorization') == 'Basic ' + base64.b64encode(value.encode()).decode():
                return uid
        return None

    def add_bot_message(self, uid, content):
        with self.lock:
            msg = copy.deepcopy(self.accounts[uid]['bot_reply'])
            msg['id'] += len(self.messages[uid]) + 1
            msg['content'] = content
            msg['content_type'] = 'text/x-markdown'
            self.messages[uid].append(msg)
        return {'result': 'success'}

    def send_message(self, value):
        # EnrollmentBot's real sender client contract, backed by synthetic history.
        recipients = value['to']
        uid = next(uid for uid, a in self.accounts.items() if recipients == [a['login']['email']])
        assert value['type'] == 'private'
        self.add_bot_message(uid, value['content'])
        return {'result': 'success'}

    async def publish(self, request):
        value = await request.json()
        uid = self.topic_ids.get(value.get('topic'))
        if uid is None or request.path.rstrip('/') != ('/other' if uid==102 else '') or 'message' not in value:
            return error(400)
        self.next_id += 1
        event = {**value, 'event':'message', 'id': f'QA{self.next_id:010d}', 'time':int(time.time())}
        self.publishes[uid] += 1
        self.ntf_history[uid].append(event)
        for queue in self.active_streams[uid]:
            queue.put_nowait(event)
        print(f'Observed synthetic bridge publish for account {uid}', flush=True)
        return web.json_response(event)

    async def stream(self, request):
        topic = request.match_info['topic']
        uid = self.topic_ids.get(topic)
        if uid is None or request.path.startswith('/other/') != (uid==102):
            return error(404)
        if uid in self.paused_streams:
            return error(503)
        since = request.query.get('since')
        if since is None:
            return error(400)
        queue = asyncio.Queue()
        self.subscriptions[uid] += 1
        self.since_history[uid].append('none' if since == 'none' else 'timestamp' if since.isdigit() else 'event')
        self.active_streams[uid].add(queue)
        print(f'Observed synthetic HTTPS subscription for account {uid}', flush=True)
        history = self.ntf_history[uid]
        # Host-only proof of an exact known synthetic event cursor, not a kind-only match.
        self.last_since_event[uid] = since if any(event['id']==since for event in history) else None
        if since.isdigit() and len(since) == 10:
            for event in history:
                if event['time'] >= int(since):
                    queue.put_nowait(event)
        elif since != 'none':
            for i, event in enumerate(history):
                if event['id'] == since:
                    for later in history[i+1:]:
                        queue.put_nowait(later)
                    break
        response = web.StreamResponse(headers={'Content-Type':'application/x-ndjson'})
        await response.prepare(request)
        async def send(value):
            await response.write(json.dumps(value).encode() + b'\n')
        try:
            await send({'event':'open','topic':topic})
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), 15)
                except TimeoutError:
                    event = {'event':'keepalive','topic':topic}
                if event is None:
                    break
                await send(event)
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
            pass
        finally:
            self.active_streams[uid].discard(queue)
        return response

    async def zulip(self, request):
        path = request.path
        print(request.method, path, flush=True)
        realm_uid = next((uid for uid, origin in ZULIP.items() if request.host == origin.removeprefix('https://')), None)
        if realm_uid is None: return error(404)
        if path == '/api/v1/server_settings': return api(**self.accounts[realm_uid]['settings'])
        if path == '/static/icon.png': return web.Response(body=PNG, content_type='image/png')
        if path == '/static/emoji.json': return web.json_response(self.data['emoji'])
        form = await request.post() if request.method == 'POST' else {}
        if path == '/api/v1/fetch_api_key':
            for uid, account in self.accounts.items():
                if uid == realm_uid and form.get('username') == account['login']['email'] and form.get('password') == PASSWORD:
                    self.logins[uid] += 1
                    print(f'Observed real synthetic authentication for account {uid}', flush=True)
                    return api(**account['login'])
            return error(401)
        uid = self.as_account(request)
        if uid is None or uid != realm_uid: return error(401)
        account = self.accounts[uid]
        if path in {'/api/v1/register','/api/v1/events'} and request.method!='DELETE':
            if uid in self.catalog_paused:
                self.catalog_failures[uid]+=1
                await asyncio.sleep(1)
                return error(503)
            self.catalog_successes[uid]+=1
        if path == '/api/v1/register':
            self.registers[uid] += 1
            return api(**account['register'])
        if path == '/api/v1/events' and request.method == 'DELETE': return api()
        if path == '/api/v1/events' and request.method == 'GET':
            await asyncio.sleep(2)
            last=int(request.query.get('last_event_id',-1))
            if account.get('personal_sounds') is True and self.access_step and uid==102:
                if request.query.get('queue_id')!=account['register']['queue_id'] or not -1<=last<=account['register']['last_event_id']:
                    return error(400)
            if self.events[uid] and last>=0:
                self.catalog_ack[uid]=max(self.catalog_ack[uid],last)
            return api(events=[event for event in self.events[uid] if event['id']>last], queue_id=account['register']['queue_id'])
        if path == '/api/v1/register_client_device': return api(device_id=uid)
        if path == '/api/v1/remove_client_device' and request.method == 'POST': return api()
        if request.method == 'DELETE' and path in {'/api/v1/events','/api/v1/register_client_device'}: return api()
        if path == '/api/v1/messages/flags': return api(messages=json.loads(form.get('messages','[]')))
        if path == '/api/v1/messages/flags/narrow': return api(processed_count=0, updated_count=0, found_oldest=True, found_newest=True, first_processed_id=None, last_processed_id=None)
        if path in {'/api/v1/typing','/api/v1/users/me/typing'}: return api()
        if request.method=='GET' and (match:=re.fullmatch(r'/api/v1/users/me/(\d+)/topics',path)):
            topics=channel_topics({**account,'messages':[*account['messages'],*self.forward_messages[uid]]},int(match[1]))
            return api(topics=topics) if topics is not None else error()
        if request.method=='GET' and (match:=re.fullmatch(r'/api/v1/messages/(\d+)',path)):
            raw=request.query.get('apply_markdown')=='false'
            if raw and uid in self.deny_raw: return error(403)
            message=requested_message({**account,'messages':[*account['messages'],*self.forward_messages[uid]]},int(match[1]),raw=raw)
            return api(message=message) if message is not None else error()
        if path == '/api/v1/messages' and request.method == 'POST':
            destination=forward_destination(uid,form)
            if destination is not None:
                self.forward_posts[uid].append(destination)
                # Echo the actual accepted synthetic submission via ordinary
                # authenticated events, including its local-id acknowledgement.
                msg=copy.deepcopy(account['messages'][1 if destination=='dm' else 0])
                self_user=next(u for u in account['register']['realm_users'] if u['user_id']==uid)
                msg.update(id=uid*100+1000+len(self.forward_posts[uid]),sender_id=uid,
                    sender_email=account['login']['email'],sender_full_name=self_user['full_name'],
                    timestamp=int(time.time()),content='<p>'+html.escape(form['content'])+'</p>',flags=['read'])
                if destination=='topic': msg['subject']='qa-forward'
                self.forward_messages[uid].append(msg)
                eid=self.events[uid][-1]['id']+1 if self.events[uid] else 0
                event_msg=copy.deepcopy(msg)
                flags=event_msg.pop('flags')
                self.events[uid].append({'id':eid,'type':'message','message':event_msg,
                    'flags':flags,'local_message_id':form.get('local_id')})
                return api(id=msg['id'])
            self.post_attempts[uid] += 1
            # Exact automatic request only; never simulate auth or infer enrollment.
            if (form.get('type') != 'direct' or set(json.loads(form.get('to','[]'))) != {account['bot_id'],uid}
                or form.get('content') != 'Подключить уведомления pulse'):
                return error(400)
            self.posts[uid] += 1
            msg = copy.deepcopy(account['bot_request'])
            msg['id'] = max(msg['id']+len(self.messages[uid]), max((m['id'] for m in self.messages[uid]),default=0)+1)
            msg['content'] = form['content']
            msg['content_type'] = 'text/x-markdown'
            self.messages[uid].append(msg)
            print(f'Observed real enrollment request for account {uid}', flush=True)
            if uid==102 and self.hold_enrollment:
                if self.pending_enrollment is not None: return error(400)
                self.pending_enrollment=(msg['id'],account['login']['email'])
            else:
                await self.bots[uid]._handle_dm(message_id=msg['id'], user_id=uid, sender_email=account['login']['email'])
            return api(id=msg['id'])
        if path == '/api/v1/messages' and request.method == 'GET':
            terms = json.loads(request.query.get('narrow','[]'))
            if any(term['operator'] in {'channel','stream'} for term in terms):
                self.navigation_serial+=1
                self.navigation_reads.append({'serial':self.navigation_serial,'user':uid,'narrow':terms})
                self.navigation_reads=self.navigation_reads[-50:]
            all_messages = [*account['messages'], *copy.deepcopy(self.messages[uid]), *copy.deepcopy(self.forward_messages[uid])]
            all_messages=[m for m in all_messages if not access_denied(account,m.get('stream_id'))]
            for term in terms:
                op, operand = term['operator'], term.get('operand')
                if op in {'channel','stream'} and access_denied(account,int(operand)): return error(404)
                if op in {'channel','stream'} and int(operand) == 4242:
                    anchor = request.query.get('anchor','newest')
                    if anchor.isdigit():
                        self.numeric_serial += 1
                        self.numeric_reads.append({'serial':self.numeric_serial,'user':uid,'anchor':int(anchor),'narrow':terms})
                        self.numeric_reads = self.numeric_reads[-50:]
                    return error(400)
                if op in {'dm','pm-with'}:
                    ids = set(operand if isinstance(operand,list) else [int(i) for i in operand.split(',')]) | {uid}
                    all_messages = [m for m in all_messages if isinstance(m['display_recipient'], list)
                                    and {u['id'] for u in m['display_recipient']} == ids]
                elif op in {'channel','stream'}:
                    all_messages = [m for m in all_messages if m.get('stream_id') == int(operand)]
                elif op == 'topic':
                    all_messages = [m for m in all_messages if m.get('subject') == operand]
                else: return error(400)
            all_messages.sort(key=lambda m:m['id'])
            raw = request.query.get('apply_markdown') == 'false'
            for m in all_messages:
                if not raw and m.get('content_type') == 'text/x-markdown':
                    m['content'] = '<p>' + html.escape(m['content']) + '</p>'
                    m['content_type'] = 'text/html'
            anchor = request.query.get('anchor','newest')
            anchor_id = {'newest':10**16,'oldest':0,'first_unread':all_messages[0]['id'] if all_messages else 0}.get(anchor)
            if anchor_id is None:
                anchor_id = int(anchor)
                self.numeric_serial += 1
                self.numeric_reads.append({'serial':self.numeric_serial,'user':uid,'anchor':anchor_id,'narrow':terms})
                self.numeric_reads = self.numeric_reads[-50:]
            return api(anchor=anchor_id, found_anchor=any(m['id']==anchor_id for m in all_messages), found_oldest=True, found_newest=True, history_limited=False, messages=all_messages)
        return error()

    async def stats(self, request):
        # Control binds host loopback only and is not forwarded to Android.
        return web.json_response({'posts': self.posts, 'logins': self.logins,
            'subscriptions':self.subscriptions,'publishes':self.publishes,'registers':self.registers,
            'post_attempts':self.post_attempts,'forward_posts':self.forward_posts,
            'catalog_event_count':{uid:len(events) for uid,events in self.events.items()},'catalog_ack':self.catalog_ack,
            'catalog_failures':self.catalog_failures,'catalog_successes':self.catalog_successes,
            'catalog_last':{uid:events[-1]['id'] if events else -1 for uid,events in self.events.items()},
            'active':{uid:len(q) for uid,q in self.active_streams.items()},
            'history_count':{uid:len(m) for uid,m in self.messages.items()},
            'navigation_reads':self.navigation_reads,'navigation_serial':self.navigation_serial,'numeric_reads':self.numeric_reads, 'numeric_serial':self.numeric_serial, 'since_history':self.since_history, 'last_since_event':self.last_since_event})

    async def control_seed_invalid_enrollment(self, request):
        # Host-only, disposable fixture. Seed before the second real login;
        # hold the valid bridge response until the device proves no activation.
        uid=102
        if self.messages[uid] or self.posts[uid] or self.logins[uid] or self.subscriptions[uid]: return error(409)
        account=self.accounts[uid]
        instruction=self.messages[101][0]['content']
        topic=topic_for_user(uid,self.secret,'qa')
        def add(text,*,spoof=False,group=False):
            msg=copy.deepcopy(account['bot_request' if spoof else 'bot_reply'])
            msg['id']=account['bot_reply']['id']+len(self.messages[uid])+1
            msg['content']=text; msg['content_type']='text/x-markdown'
            if group:
                other=next(u for u in account['messages'][2]['display_recipient'] if u['id']==103)
                msg['display_recipient'].append(copy.deepcopy(other))
            self.messages[uid].append(msg)
        def separator(): add('QA separator',spoof=True)
        add(instruction); add(NTFY[uid]); separator()  # incomplete
        add(NTFY[uid]); add(instruction); add(topic); separator()  # wrong order
        for value in (instruction,NTFY[uid],topic): add(value,spoof=True)
        separator()
        for value in (instruction,NTFY[uid],topic): add(value,group=True)
        separator()
        add(instruction); add('http://wrong.invalid'); add(topic); separator()
        add(instruction); add(NTFY[uid]); add('not-a-valid-topic'); separator()
        add('Привет! Персональная подписка создана, но публичный адрес ntfy пока не настроен. Подключить мобильный клиент сейчас нельзя. Тестовое уведомление уже отправлено.'); separator()
        self.hold_enrollment=True
        return web.json_response({'count':len(self.messages[uid])})

    async def control_release_enrollment(self, request):
        if not self.hold_enrollment or self.pending_enrollment is None or self.subscriptions[102]!=0: return error(409)
        message_id,email=self.pending_enrollment
        self.pending_enrollment=None; self.hold_enrollment=False
        await self.bots[102]._handle_dm(message_id=message_id,user_id=102,sender_email=email)
        return web.json_response({'ok':True,'count':len(self.messages[102])})

    async def control_catalog(self, request):
        # Host-only control mutates the actual authenticated directory. No app
        # injection; login/register or ordinary realm_user events expose it.
        mode=(await request.json()).get('mode')
        uid=102
        account=self.accounts[uid]
        users=account['register']['realm_users']
        bot=next((u for u in users if u['user_id']==account['bot_id']),None)
        if bot is None or mode not in {'absent','ambiguous','inactive','human','replacement'}:
            return error(400)
        if mode=='replacement':
            if not self.active_streams[uid] or self.events[uid]: return error(409)
            replacement=copy.deepcopy(bot); replacement['user_id']=89
            replacement['email']='qa-replacement@example.invalid'; replacement['delivery_email']=replacement['email']
            bot['is_active']=False
            users.append(replacement)
            previous=account['register']['last_event_id']
            self.events[uid].extend([
                {'id':previous+1,'type':'realm_user','op':'update','person':{'user_id':account['bot_id'],'is_active':False}},
                {'id':previous+2,'type':'realm_user','op':'add','person':replacement},
            ])
            account['register']['last_event_id']=previous+2
        else:
            if self.logins[uid] or self.post_attempts[uid] or self.subscriptions[uid]: return error(409)
            if mode=='absent': users.remove(bot)
            if mode=='inactive': bot['is_active']=False
            if mode=='human': bot.update(is_bot=False,bot_type=None)
            if mode=='ambiguous':
                clone=copy.deepcopy(bot); clone['user_id']=89
                clone['email']='qa-duplicate@example.invalid'; clone['delivery_email']=clone['email']
                users.append(clone)
        return web.json_response({'ok':True,'mode':mode})

    async def control_catalog_availability(self, request):
        params=await request.json()
        uid=params.get('user')
        if uid not in self.accounts: return error(400)
        if params.get('pause') is True: self.catalog_paused.add(uid)
        elif params.get('pause') is False: self.catalog_paused.discard(uid)
        else: return error(400)
        return web.json_response({'ok':True})

    async def control_legacy_fcm_fixture(self, request):
        if any(self.logins.values()) or any(self.registers.values()) or any(self.subscriptions.values()):
            return error(409)
        # Legacy plaintext FCM is deliberately ignored by FL>=468 accounts.
        # Test a compatible pre-E2EE realm with real authenticated snapshots.
        for account in self.accounts.values():
            account['settings']['zulip_feature_level']=467
            account['register']['zulip_feature_level']=467
        return web.json_response({'ok':True,'feature':467})

    async def control_ux_raw(self, request):
        params=await request.json()
        uid=params.get('user')
        if uid not in self.accounts or type(params.get('deny')) is not bool: return error(400)
        if params['deny']: self.deny_raw.add(uid)
        else: self.deny_raw.discard(uid)
        return web.json_response({'ok':True})

    async def control_stream(self, request):
        params = await request.json()
        uid = int(params['user'])
        if uid not in self.accounts: return error(400)
        if params['pause']:
            self.paused_streams.add(uid)
            for queue in self.active_streams[uid]: queue.put_nowait(None)
        else:
            self.paused_streams.discard(uid)
        return web.json_response({'ok':True})

    async def control_replay(self, request):
        params = await request.json()
        uid = int(params['user'])
        if uid not in self.accounts: return error(400)
        event = next((e for e in self.ntf_history[uid] if e['id']==params['event_id']),None)
        if event is None: return error(404)
        queued = len(self.active_streams[uid])
        for queue in self.active_streams[uid]: queue.put_nowait(event)
        return web.json_response({'ok':queued>0,'queued':queued})

    async def control_audit(self, request):
        # Host-only synthetic canaries; never printed or written to device logs.
        events=[event for history in self.ntf_history.values() for event in history]
        return web.json_response({'topics':list(self.topic_ids), 'endpoint':NTFY[101], 'endpoints':list(NTFY.values()),
            'clicks':sorted({e['click'] for e in events if e.get('click')}),
            'previews':sorted({e['message'] for e in events if e.get('message','').startswith(('**QA Sender:** QA bridge ','**QA Sender:** QA personal ','QA negative '))}),
            'credentials':[PASSWORD,*[a['login']['api_key'] for a in self.accounts.values()]]})

    async def control_publish(self, request):
        params = await request.json()
        uid = int(params['user'])
        kind = int(params['kind'])
        if uid not in self.accounts or not 1 <= kind <= 5: return error(400)
        message = self.accounts[uid]['messages'][kind-1]
        channel = message['type'] == 'stream'
        candidate = NotificationCandidate(message_id=message['id'], date_sent=datetime.now(timezone.utc),
            sender_id=103, sender_full_name='QA Sender', target_user_id=uid, target_full_name='QA',
            content=f'QA bridge {uid} {kind}', topic_name=message['subject'] if channel else '', is_channel_message=channel,
            stream_id=42 if channel else None, stream_name='qa-channel' if channel else None,
            dm_user_ids=tuple(sorted(u['id'] for u in message['display_recipient'])) if not channel else ())
        class DB:
            def fetch_candidates(self): return [candidate]
            def recheck_unread(self, keys): return set(keys)
        poller = NotificationPoller(database=DB(), ntfy=self.ntfy[uid], zulip_site=ZULIP[uid],
            topic_secret=self.secret, topic_prefix='qa')
        sent, failed = await poller.scan_once()
        event_id = self.ntf_history[uid][-1]['id'] if sent==1 else None
        if sent==1 and params.get('cache') is False:
            self.ntf_history[uid].pop()
        return web.json_response({'sent':sent,'failed':failed,'message_id':message['id'],
            'event_id':event_id})

    async def control_personal_access(self, request):
        params=await request.json()
        if (not isinstance(params,dict) or set(params)!={'user','mode'}
                or type(params['user']) is not int or params['user']!=102
                or self.access_step>=len(MODES) or params['mode']!=MODES[self.access_step]):
            return error(400)
        uid=102
        account=self.accounts[uid]
        previous=account['register']['last_event_id']
        if (not self.logins[uid] or not self.registers[uid]
                or len(self.events[uid])!=self.access_step or self.events[101]
                or (self.events[uid] and (self.events[uid][-1]['id']!=previous
                                        or self.catalog_ack[uid]!=previous))):
            return error(409)
        mode=params['mode']
        try:
            updated,event,saved=change_access(account,uid,mode,self.access_saved)
        except ValueError:
            return error(409)
        account.update(updated)
        self.events[uid].append(event)
        self.access_saved=saved
        self.access_step+=1
        return web.json_response({'user':uid,'mode':mode,'stream_id':46 if mode=='delete-picker' else 45,
                                  'event_id':event['id']})

    async def control_personal_sound_publish(self, request):
        # Host-only and opt-in. Never infer a channel from title or arbitrary
        # input; use the actual pinned Dart fixture and authenticated realm.
        params = await request.json()
        if not isinstance(params, dict) or set(params) != {'user', 'case'}:
            return error(400)
        uid, case = params['user'], params['case']
        if type(uid) is not int or uid not in self.accounts:
            return error(400)
        resolved = personal_candidate(self.accounts[uid], uid, case)
        if resolved is None:
            return error(400)
        message, options = resolved
        candidate = NotificationCandidate(message_id=message['id'],
            date_sent=datetime.now(timezone.utc), sender_id=103, sender_full_name='QA Sender',
            target_user_id=uid, target_full_name='QA', content=f'QA personal {uid} {case}',
            topic_name=message['subject'], is_channel_message=True,
            stream_id=message['stream_id'], stream_name=message['display_recipient'],
            dm_user_ids=(), folder_name=options['folder_name'],
            user_message_flags=options['user_message_flags'])
        class DB:
            def fetch_candidates(self): return [candidate]
            def recheck_unread(self, keys): return set(keys)
        poller = NotificationPoller(database=DB(), ntfy=self.ntfy[uid], zulip_site=ZULIP[uid],
            topic_secret=self.secret, topic_prefix='qa',
            default_priority=options['default_priority'], folder_priorities={'qa-max':5})
        before = self.publishes[uid]
        sent, failed = await poller.scan_once()
        if sent != 1 or failed != 0 or self.publishes[uid] != before+1:
            return error(409)
        event = self.ntf_history[uid][-1]
        if event.get('priority') != options['expected_priority']:
            return error(409)
        return web.json_response({'sent':sent,'failed':failed,'message_id':message['id'],
            'event_id':event['id']})

    async def control_personal_test_publish(self, request):
        # Synthetic wire form of pinned EnrollmentBot test (no new enrollment
        # DM or bot-history mutation). Only for the opt-in personal fixture.
        params=await request.json()
        if not isinstance(params,dict) or set(params)!={'user'}: return error(400)
        uid=params['user']
        if type(uid) is not int or uid not in self.accounts: return error(400)
        payload=personal_test_payload(self.accounts[uid],uid)
        if payload is None: return error(400)
        before=self.publishes.copy()
        sent=await self.ntfy[uid].send(topic=topic_for_user(uid,self.secret,'qa'),**payload)
        if not sent or self.publishes!={**before,uid:before[uid]+1}: return error(409)
        event=self.ntf_history[uid][-1]
        if event.get('priority')!=3 or event.get('click') is not None: return error(409)
        return web.json_response({'sent':True,'failed':0,'message_id':None,'event_id':event['id']})

    async def control_negative(self, request):
        # Deliberately malformed synthetic messages, not valid poller output.
        params = await request.json()
        uid = int(params['user'])
        case = params['case']
        if uid not in self.accounts or case not in {'absent','wrong','wrong-account','cross-realm','malformed','deleted','inaccessible'}:
            return error(400)
        missing = uid * 100 + 99
        links = {'absent': None, 'wrong': 'https://wrong.invalid/#narrow/channel/42-qa-channel/topic/qa-topic/near/10101',
            'wrong-account': f'{ZULIP[uid]}/#narrow/dm/{102 if uid==101 else 101},103/near/{missing}',
            'cross-realm': f'{ZULIP[101 if uid==102 else 102]}/#narrow/channel/42-qa-channel/topic/qa-topic/near/{(101 if uid==102 else 102)*100+1}',
            'malformed': f'{ZULIP[uid]}/#narrow/channel/42-qa-channel/topic/qa-topic/near/0',
            'deleted': f'{ZULIP[uid]}/#narrow/channel/42-qa-channel/topic/qa-topic/near/{missing}',
            'inaccessible': f'{ZULIP[uid]}/#narrow/channel/4242-unavailable/topic/qa-topic/near/{missing}'}
        topic = topic_for_user(uid, self.secret, 'qa')
        sent = await self.ntfy[uid].send(topic=topic,title='QA negative', message=f'QA negative {case}',click=links[case])
        return web.json_response({'sent':sent,'event_id':self.ntf_history[uid][-1]['id'] if sent else None,'message_id':missing})


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('fixture','ca','cert','key'): parser.add_argument(arg,type=Path)
    args = parser.parse_args()
    state = Fixture(json.loads(args.fixture.read_text()))
    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(args.cert,args.key)
    client_tls = ssl.create_default_context(cafile=args.ca)
    async with ClientSession(connector=TCPConnector(ssl=client_tls)) as session:
        state.ntfy = {uid:NtfyClient(session=session,host=origin,auth_token=None) for uid,origin in NTFY.items()}
        state.bots = {uid:EnrollmentBot(zuliprc_path=Path('/unused-synthetic'),ntfy=state.ntfy[uid],ntfy_public_url=origin,
            topic_secret=state.secret,topic_prefix='qa',loop=asyncio.get_running_loop()) for uid,origin in NTFY.items()}
        for bot in state.bots.values(): bot.sender_client = state
        zulip = web.Application(); zulip.router.add_route('*','/{tail:.*}',state.zulip)
        second = web.Application(); second.router.add_route('*','/{tail:.*}',state.zulip)
        ntfy = web.Application(); ntfy.router.add_post('/',state.publish); ntfy.router.add_get('/{topic}/json',state.stream)
        ntfy.router.add_post('/other',state.publish); ntfy.router.add_post('/other/',state.publish); ntfy.router.add_get('/other/{topic}/json',state.stream)
        control = web.Application(); control.router.add_get('/stats',state.stats); control.router.add_post('/publish',state.control_publish)
        control.router.add_post('/ux-raw',state.control_ux_raw); control.router.add_post('/stream-control',state.control_stream); control.router.add_post('/replay',state.control_replay)
        control.router.add_get('/audit',state.control_audit)
        control.router.add_post('/negative',state.control_negative)
        control.router.add_post('/personal-sound-publish',state.control_personal_sound_publish)
        control.router.add_post('/personal-access',state.control_personal_access)
        control.router.add_post('/personal-test-publish',state.control_personal_test_publish)
        control.router.add_post('/seed-invalid-enrollment',state.control_seed_invalid_enrollment)
        control.router.add_post('/release-enrollment',state.control_release_enrollment)
        control.router.add_post('/catalog',state.control_catalog)
        control.router.add_post('/catalog-availability',state.control_catalog_availability)
        control.router.add_post('/legacy-fcm-fixture',state.control_legacy_fcm_fixture)
        runners = []
        try:
            for app, port, tls in ((ntfy,18766,server_tls),(zulip,18765,server_tls),(second,18768,server_tls),(control,18767,None)):
                runner = web.AppRunner(app,access_log=None)
                await runner.setup(); runners.append(runner)
                await web.TCPSite(runner,'127.0.0.1',port,ssl_context=tls).start()
            # First account has exact bridge-produced three replies before login.
            await state.bots[101]._handle_dm(message_id=1,user_id=101,sender_email=state.accounts[101]['login']['email'])
            assert len(state.messages[101]) == 3 and not state.messages[102]
            print('Managed synthetic fixture ready',flush=True)
            await asyncio.Event().wait()
        finally:
            for runner in reversed(runners): await runner.cleanup()


if __name__ == '__main__':
    asyncio.run(main())
