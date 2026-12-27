#!/usr/bin/env python3
"""Synthetic TLS-only ntfy stream for the native tracer and foreground tests."""
import argparse
import http.server
import json
from pathlib import Path
import ssl
import threading
import time
import urllib.parse

TOPICS = {'synthetic_ntf_01', 'synthetic_ntf_03_first', 'synthetic_ntf_03_second'}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_):
        pass

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        topic = url.path.removeprefix('/').removesuffix('/json')
        if topic not in TOPICS or url.path != f'/{topic}/json':
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-ndjson')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.close_connection = True

        def emit(event):
            self.wfile.write(json.dumps(event).encode() + b'\n')
            self.wfile.flush()

        try:
            emit({'event': 'open', 'topic': topic})
            print('Observed synthetic HTTPS stream:', topic, flush=True)
            if topic == 'synthetic_ntf_01':
                assert url.query == 'since=none'
                # Malformed and wrong-topic messages must be ignored, not posted.
                self.wfile.write(b'{invalid json}\n')
                emit({'event': 'message', 'topic': 'incorrect', 'id': 'Synthetic001',
                      'message': 'Wrong topic'})
                # Wait until the actual bridge client publishes via TLS POST.
                ready = self.server.ready.wait(timeout=45)
                if ready:
                    emit(self.server.tracer_event)
                else:
                    print('No synthetic publish observed', flush=True)
            for _ in range(60):
                time.sleep(2)
                emit({'event': 'keepalive', 'topic': topic})
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            pass

    def do_POST(self):
        if self.path != '/':
            self.send_error(404)
            return
        size = int(self.headers.get('Content-Length', 0))
        if not 0 < size < 4096:
            self.send_error(400)
            return
        try:
            payload = json.loads(self.rfile.read(size))
            assert payload['topic'] == 'synthetic_ntf_01'
            assert payload['title'] == 'NTF-01 tracer'
            assert payload['message'] == 'Synthetic notification'
            assert payload['priority'] == 5
            assert 'click' not in payload
        except (ValueError, KeyError, TypeError, AssertionError):
            self.send_error(400)
            return
        self.server.tracer_event = {**payload, 'event': 'message', 'id': 'Synthetic002',
                                    'time': int(time.time())}
        self.server.ready.set()
        print('Observed synthetic HTTPS bridge publish', flush=True)
        self.send_response(200)
        self.send_header('Content-Length', '2')
        self.end_headers()
        self.wfile.write(b'{}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cert', type=Path)
    parser.add_argument('key', type=Path)
    args = parser.parse_args()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(args.cert, args.key)
    with http.server.ThreadingHTTPServer(('127.0.0.1', 18766), Handler) as server:
        server.ready = threading.Event()
        server.socket = context.wrap_socket(server.socket, server_side=True)
        print('Synthetic TLS endpoint ready', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
