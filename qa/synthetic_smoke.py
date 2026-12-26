"""Loopback-only Zulip API fixture and strict ADB smoke for the real debug APK."""
import base64
import http.server
import json
import re
import subprocess
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET

MODE, FIXTURE = sys.argv[1:]
with open(FIXTURE, encoding="utf-8") as f:
    data = json.load(f)
EMAIL = data["login"]["email"]
PASSWORD = "qa-login-only"
SERIAL = "emulator-5556"
APP = "com.zulipmobile/com.zulip.flutter.MainActivity"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        # Do not log request query strings, headers, credentials, or bodies.
        pass

    def send_data(self, body, content_type="application/json", status=200):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def api(self, **fields):
        self.send_data(dict(result="success", msg="", **fields))

    def error(self, status=404):
        self.send_data({"result": "error", "msg": "unsupported synthetic request"},
                       status=status)

    def form(self):
        size = int(self.headers.get("Content-Length", 0))
        if size > 65536:
            return {}
        return urllib.parse.parse_qs(self.rfile.read(size).decode())

    def authenticated(self):
        expected = "Basic " + base64.b64encode(
            (EMAIL + ":" + data["login"]["api_key"]).encode()).decode()
        if self.headers.get("Authorization") != expected:
            self.error(401)
            return False
        return True

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        path = url.path
        print("GET", path, flush=True)
        if path == "/api/v1/server_settings":
            self.api(**data["settings"])
        elif path == "/static/icon.png":
            self.send_data(PNG, "image/png")
        elif path == "/static/emoji.json":
            self.send_data(data["emoji"])
        elif not self.authenticated():
            return
        elif path == "/api/v1/events":
            time.sleep(2)
            self.api(events=[], queue_id=data["register"]["queue_id"])
        elif path == "/api/v1/messages":
            query = urllib.parse.parse_qs(url.query)
            narrow = json.loads(query.get("narrow", ["[]"])[0])
            ops = {term["operator"] for term in narrow}
            if ops.intersection({"channel", "stream", "topic"}):
                msgs = [data["channel"]]
                print("synthetic channel read", flush=True)
            elif ops.intersection({"dm", "pm-with"}):
                msgs = [data["dm"]]
                print("synthetic DM read", flush=True)
            elif not ops:
                msgs = [data["channel"], data["dm"]]
            else:
                self.error()
                return
            anchor = query.get("anchor", ["first_unread"])[0]
            if anchor == "newest":
                anchor_id = 10**16
            elif anchor == "oldest":
                anchor_id = 0
            elif anchor == "first_unread":
                anchor_id = msgs[0]["id"]
            else:
                anchor_id = int(anchor)
            self.api(anchor=anchor_id, found_anchor=any(m["id"] == anchor_id for m in msgs),
                     found_oldest=True, found_newest=True, history_limited=False, messages=msgs)
        else:
            self.error()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        print("POST", path, flush=True)
        form = self.form()
        if path == "/api/v1/fetch_api_key":
            if form.get("username") == [EMAIL] and form.get("password") == [PASSWORD]:
                self.api(**data["login"])
            else:
                self.error(401)
        elif not self.authenticated():
            return
        elif path == "/api/v1/register":
            self.api(**data["register"])
        elif path == "/api/v1/register_client_device":
            self.api(device_id=1)
        elif path == "/api/v1/messages/flags":
            self.api(messages=json.loads(form.get("messages", ["[]"])[0]))
        elif path == "/api/v1/messages/flags/narrow":
            self.api(processed_count=0, updated_count=0, found_oldest=True,
                     found_newest=True, first_processed_id=None, last_processed_id=None)
        elif path in {"/api/v1/typing", "/api/v1/users/me/typing"}:
            self.api()
        else:
            self.error()

    def do_DELETE(self):
        path = urllib.parse.urlsplit(self.path).path
        print("DELETE", path, flush=True)
        if self.authenticated():
            if path == "/api/v1/events":
                self.api()
            else:
                self.error()


def adb(*args, timeout=30):
    return subprocess.check_output(["adb", "-s", SERIAL, *args], text=True,
                                   stderr=subprocess.STDOUT, timeout=timeout)


def nodes():
    try:
        # Flutter accessibility semantics are exposed through UIAutomator.
        adb("shell", "rm", "-f", "/sdcard/ntf-qa.xml")
        adb("shell", "uiautomator", "dump", "/sdcard/ntf-qa.xml", timeout=15)
        xml = adb("exec-out", "cat", "/sdcard/ntf-qa.xml", timeout=10)
        return list(ET.fromstring(xml).iter("node"))
    except (subprocess.SubprocessError, ET.ParseError):
        return []


def label(node):
    return " ".join((node.get("text", ""), node.get("content-desc", ""))).strip()


def wait_for(predicate, name, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        for node in nodes():
            if predicate(node):
                print("Observed:", name, flush=True)
                return node
        time.sleep(1)
    raise RuntimeError("Not observed: " + name)


def visible(value, seconds=60):
    return wait_for(lambda node: value.casefold() in label(node).casefold(), value, seconds)


def tap(node):
    bounds = [int(x) for x in re.findall(r"\d+", node.attrib["bounds"])]
    if len(bounds) != 4 or bounds[0] == bounds[2] or bounds[1] == bounds[3]:
        raise RuntimeError("Invalid tap bounds")
    adb("shell", "input", "tap", str((bounds[0] + bounds[2]) // 2),
        str((bounds[1] + bounds[3]) // 2))


def field(name, value):
    node = wait_for(lambda n: "EditText" in n.get("class", "")
                    and name.casefold() in label(n).casefold(), name)
    tap(node)
    adb("shell", "input", "text", value)


def smoke():
    print(adb("shell", "am", "start", "-W", "-n", APP))
    visible("Choose account")
    tap(visible("Add an account"))
    url = wait_for(lambda n: "EditText" in n.get("class", ""), "realm URL")
    tap(url)
    adb("shell", "input", "text", "http://127.0.0.1:18765")
    adb("shell", "input", "keyevent", "4")
    tap(visible("Continue"))
    field("Email address", EMAIL)
    field("Password", PASSWORD)
    # IME Go invokes the actual password form submission.
    adb("shell", "input", "keyevent", "66")
    visible("Inbox", 90)
    visible("qa-channel")
    tap(visible("qa-topic"))
    visible("QA channel marker")
    adb("shell", "input", "keyevent", "4")
    visible("Inbox")
    tap(visible("Other User"))
    visible("QA DM marker")
    adb("shell", "input", "keyevent", "4")
    visible("Inbox")
    adb("shell", "am", "force-stop", "com.zulipmobile")
    print(adb("shell", "am", "start", "-W", "-n", APP))
    # A single persisted account should go directly into the app. If the
    # account chooser appears instead, verify that the same realm is present.
    node = wait_for(lambda n: any(s in label(n).casefold()
                    for s in ("inbox", "qa only")), "persisted Inbox or QA account", 90)
    if "inbox" not in label(node).casefold():
        tap(node)
    visible("Inbox")
    visible("qa-channel")
    print("Device smoke PASS: login, channel/topic, DM, return, restart", flush=True)


if MODE == "serve":
    with http.server.ThreadingHTTPServer(("127.0.0.1", 18765), Handler) as server:
        server.serve_forever()
elif MODE == "smoke":
    smoke()
else:
    raise SystemExit("unknown mode")
