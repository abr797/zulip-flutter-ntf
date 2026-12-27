"""Validate the actual raw synthetic HTTP response before exact APK build."""
import base64
import http.client
import http.server
import json
from pathlib import Path
import runpy
import sys
import threading
import urllib.parse

fixture = Path(sys.argv[1])
script = Path(__file__).with_name('synthetic_smoke.py')
argv = sys.argv
sys.argv = [str(script), 'test', str(fixture)]
try:
    module = runpy.run_path(str(script))
finally:
    sys.argv = argv
raw = json.loads(fixture.read_text())
with http.server.ThreadingHTTPServer(('127.0.0.1', 0), module['Handler']) as server:
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)

    def request(method, path, *, fields=None, auth=None, status=200):
        headers = {'Content-Type': 'application/x-www-form-urlencoded'}
        if auth is not None:
            headers['Authorization'] = auth
        conn.request(method, path, body=urllib.parse.urlencode(fields) if fields else None, headers=headers)
        response = conn.getresponse()
        assert response.status == status, (method, path.split('?')[0], response.status)
        return json.loads(response.read())

    try:
        settings = request('GET', '/api/v1/server_settings')
        assert settings['result'] == 'success'
        login = request('POST', '/api/v1/fetch_api_key', fields={'username': raw['login']['email'], 'password': module['PASSWORD']})
        assert login['result'] == 'success' and login['api_key'] == raw['login']['api_key']
        request('POST', '/api/v1/register', auth='Basic invalid', status=401)
        auth = 'Basic ' + base64.b64encode((login['email'] + ':' + login['api_key']).encode()).decode()
        register = request('POST', '/api/v1/register', auth=auth)
        assert register['result'] == 'success'
        assert register['subscriptions'][0]['color'] == '#ff0000'
        assert register['unread_msgs']['count'] == 2
        recent = register['recent_private_conversations']
        unread_dms = register['unread_msgs']['pms']
        assert len(recent) == len(unread_dms) == 1
        assert recent[0]['user_ids'] == [unread_dms[0]['other_user_id']]
        assert recent[0]['max_message_id'] == raw['dm']['id'] == unread_dms[0]['unread_message_ids'][0]
        for op, marker in [('channel', 'QA channel marker'), ('dm', 'QA DM marker')]:
            query = urllib.parse.urlencode({'narrow':json.dumps([{'operator':op,'operand':42}]),'anchor':'newest'})
            result = request('GET', '/api/v1/messages?' + query, auth=auth)
            assert result['result'] == 'success' and marker in result['messages'][0]['content']
        print('Actual loopback HTTP fixture preflight PASS: authentication, register, channel, DM', flush=True)
    finally:
        conn.close()
        server.shutdown()
        worker.join(timeout=5)
