"""Loopback-only Zulip API fixture and strict ADB smoke for the real debug APK."""
import base64
import http.server
import json
import re
import shlex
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
APP = "io.github.abr797.pulse/com.zulip.flutter.MainActivity"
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
        print("Synthetic response:", self.command, urllib.parse.urlsplit(self.path).path, status, flush=True)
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
            print("Synthetic authentication rejected", flush=True)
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
                print("Synthetic password authentication accepted", flush=True)
                self.api(**data["login"])
            else:
                self.error(401)
        elif not self.authenticated():
            return
        elif path == "/api/v1/register":
            print("Synthetic authenticated register accepted", flush=True)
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


# Never emit raw UI trees or logcat: Flutter debug logs may contain FCM
# tokens. Only sanitized UI labels and known diagnostic metadata are printed.
last_dump_status = "not attempted"


def nodes():
    global last_dump_status
    try:
        # Flutter accessibility semantics are exposed through UIAutomator.
        adb("shell", "rm", "-f", "/sdcard/ntf-qa.xml", timeout=5)
        result = adb("shell", "uiautomator", "dump", "/sdcard/ntf-qa.xml", timeout=20)
        if "ERROR" in result:
            last_dump_status = ("no idle state" if "idle" in result.lower()
                                else "UIAutomator error")
            return []
        xml = adb("exec-out", "cat", "/sdcard/ntf-qa.xml", timeout=10)
        result = list(ET.fromstring(xml).iter("node"))
        last_dump_status = f"{len(result)} nodes"
        return result
    except (subprocess.SubprocessError, ET.ParseError) as error:
        last_dump_status = type(error).__name__
        return []
    finally:
        adb("shell", "rm", "-f", "/sdcard/ntf-qa.xml", timeout=5)


def label(node):
    return " ".join((node.get("text", ""), node.get("content-desc", ""),
                     node.get("hint", ""))).strip()


def safe_label(node):
    if "EditText" in node.get("class", "") or node.get("password") == "true":
        return "[input redacted]"
    result = label(node)
    for secret in (EMAIL, PASSWORD, data["login"]["api_key"]):
        if secret:
            result = result.replace(secret, "[redacted]")
    result = re.sub(r"https?://[^\s]+", "[url]", result)
    result = re.sub(r"[A-Za-z0-9_+/=-]{24,}", "[redacted]", result)
    return result[:120]


def diagnose(last_nodes):
    print("Final UI dump status:", last_dump_status, flush=True)
    for node in last_nodes[:50]:
        print("UI:", node.get("package", ""), node.get("class", ""),
              node.get("resource-id", ""), repr(safe_label(node)), flush=True)
    for args, allow in [
        (("shell", "dumpsys", "activity", "activities"), ("mResumedActivity", "topResumedActivity")),
        (("shell", "dumpsys", "window"), ("mCurrentFocus", "mFocusedApp")),
    ]:
        try:
            for line in adb(*args, timeout=10).splitlines():
                if any(marker in line for marker in allow):
                    # Only component names, not intent extras or logcat.
                    match = re.search(r"[\w.]+/[\w.$]+", line)
                    if match:
                        print("Foreground:", match.group(), flush=True)
        except subprocess.SubprocessError:
            print("Foreground probe unavailable", flush=True)


def wait_for(predicate, name, seconds=60):
    deadline = time.monotonic() + seconds
    last_nodes = []
    while time.monotonic() < deadline:
        current = nodes()
        if current:
            last_nodes = current
        for node in current:
            if predicate(node):
                print("Observed:", name, flush=True)
                return node
        time.sleep(1)
    diagnose(last_nodes)
    # Do not publish raw logcat. Report only known exception categories for
    # the exact baseline register route, if available.
    if name == "Inbox":
        try:
            log = adb("logcat", "-d", "-s", "flutter", timeout=10)
            matches = set()
            for line in log.splitlines():
                if "Error fetching initial snapshot:" not in line:
                    continue
                for category in ("MalformedServerResponseException", "NetworkException", "ZulipApiException", "Server5xxException", "TypeError", "FormatException", "AssertionError"):
                    if category in line:
                        matches.add(category)
                mismatch = re.search(r"type '[A-Za-z0-9_<>?, ]+' is not a subtype of type '[A-Za-z0-9_<>?, ]+'", line)
                if mismatch:
                    matches.add(mismatch.group(0))
            print("Initial snapshot diagnostic categories:", sorted(matches), flush=True)
        except subprocess.SubprocessError:
            print("Initial snapshot diagnostic unavailable", flush=True)
    raise RuntimeError("Not observed: " + name)


def visible(value, seconds=60):
    return wait_for(lambda node: node.get("package") == "io.github.abr797.pulse"
                    and value.casefold() in label(node).casefold(), value, seconds)


def button(value, seconds=60):
    return wait_for(lambda node: node.get("package") == "io.github.abr797.pulse"
                    and node.get("clickable") == "true"
                    and value.casefold() in label(node).casefold(),
                    value + " button", seconds)


def tap(node):
    bounds = [int(x) for x in re.findall(r"\d+", node.attrib["bounds"])]
    if len(bounds) != 4 or bounds[0] == bounds[2] or bounds[1] == bounds[3]:
        raise RuntimeError("Invalid tap bounds")
    adb("shell", "input", "tap", str((bounds[0] + bounds[2]) // 2),
        str((bounds[1] + bounds[3]) // 2))


def login_fields(current):
    """Recognize only the pinned two-field Zulip login form.

    Flutter can omit hint/text from EditText accessibility nodes. The
    pinned form puts username above password; only use this fallback on
    the observed login screen, never on a generic two-field screen.
    """
    app_nodes = [n for n in current if n.get("package") == "io.github.abr797.pulse"]
    if not any(n.get("clickable") == "true" and label(n).casefold() == "log in"
               for n in app_nodes):
        return None
    if not any("password" in label(n).casefold() and n.get("class") == "android.widget.Button"
               for n in app_nodes):
        return None
    fields = [n for n in app_nodes if n.get("class") == "android.widget.EditText"
              and n.get("enabled") != "false"]
    if len(fields) != 2:
        return None

    def rect(n):
        return [int(x) for x in re.findall(r"\d+", n.get("bounds", ""))]

    if any(len(rect(n)) != 4 or rect(n)[0] >= rect(n)[2]
           or rect(n)[1] >= rect(n)[3] for n in fields):
        return None
    fields.sort(key=lambda n: rect(n)[1])
    if rect(fields[0])[3] > rect(fields[1])[1]:
        return None
    marked = [n for n in fields if n.get("password") == "true"]
    if marked and (len(marked) != 1 or marked[0] is not fields[1]):
        return None
    return fields


def field(index, name, value):
    deadline = time.monotonic() + 60
    last_nodes = []
    while time.monotonic() < deadline:
        current = nodes()
        if current:
            last_nodes = current
        fields = login_fields(current)
        if fields is not None:
            print("Observed: login form / " + name, flush=True)
            tap(fields[index])
            # Pass only the fixed synthetic credentials, quoting remote
            # shell metacharacters. Never print entered values.
            adb("shell", "input", "text", shlex.quote(value))
            return
        time.sleep(1)
    diagnose(last_nodes)
    raise RuntimeError("Not observed: unambiguous login form / " + name)


def smoke():
    print(adb("shell", "am", "start", "-W", "-n", APP), flush=True)
    visible("Choose account", 90)
    tap(button("Add an account"))
    url = wait_for(lambda n: n.get("package") == "io.github.abr797.pulse"
                   and "EditText" in n.get("class", ""), "realm URL")
    tap(url)
    adb("shell", "input", "text", "http://127.0.0.1:18765")
    tap(button("Continue"))
    field(0, "username", EMAIL)
    field(1, "password", PASSWORD)
    # The disposable AVD has a hardware keyboard. Never use Android Back
    # to dismiss the IME: a stale IME state can pop the entire login route.
    # Require the actual submit button after entering both credentials.
    tap(button("Log in"))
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
    adb("shell", "am", "force-stop", "io.github.abr797.pulse")
    print(adb("shell", "am", "start", "-W", "-n", APP), flush=True)
    # A single persisted account should go directly into the app. If the
    # account chooser appears instead, verify that the same realm is present.
    node = wait_for(lambda n: n.get("package") == "io.github.abr797.pulse" and any(s in label(n).casefold()
                    for s in ("inbox", "http://127.0.0.1:18765")), "persisted Inbox or QA account", 90)
    if "inbox" not in label(node).casefold():
        tap(node)
    visible("Inbox")
    visible("qa-channel")
    print("Device smoke PASS: login, channel/topic, DM, return, restart", flush=True)


if __name__ == "__main__":
    if MODE == "serve":
        with http.server.ThreadingHTTPServer(("127.0.0.1", 18765), Handler) as server:
            server.serve_forever()
    elif MODE == "smoke":
        smoke()
    else:
        raise SystemExit("unknown mode")
