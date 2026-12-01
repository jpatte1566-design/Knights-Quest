#!/usr/bin/env python3
"""KnightQuest smart room sign for a Raspberry Pi.

Turns a Raspberry Pi with a screen into a Knights Tag for the demo:

* It shows a room sign with a QR code. The code inside changes every minute.
  It's HMAC(secret, current minute): the same rotating ID a real tag broadcasts,
  so a photo of the sign stops working a couple of minutes later.
* It broadcasts the same code over Bluetooth LE as "KQ-<room>" (best effort,
  needs sudo). A scanner app such as nRF Connect shows it changing.
* It reports in to the server every 20 seconds, so the admin dashboard shows
  the tag online, and offline shortly after you unplug it.

Setup on the Pi (Raspberry Pi OS with desktop):

    sudo apt install -y python3-qrcode
    curl -O http://LAPTOP-IP:8000/dev/pi/knightquest_sign.py
    python3 knightquest_sign.py --server http://LAPTOP-IP:8000 --kiosk

After that it remembers the server, so  python3 knightquest_sign.py --kiosk  is enough.
Stop it with Ctrl+C in the terminal. In kiosk mode, Alt+F4 closes the sign window.
Works with Python 3.9 or newer. Needs only the standard library plus qrcode.
"""
from __future__ import annotations

import argparse
import email.utils
import hashlib
import hmac
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SIGN_PORT = 8765
HEARTBEAT_SECONDS = 20
DEFAULT_TAG = "KT-SH-1-R101"
DEFAULT_KEY = "ap-demo-key"
# The server, tag and key this Pi last connected with, so "python3 knightquest_sign.py --kiosk" is enough.
SETTINGS_FILE = Path.home() / ".knightquest-sign.json"


# ---------------------------------------------------------------------------
# The rotating code. Must stay identical to app/tag_crypto.py on the server.

def ephemeral_id(secret_hex: str, window: int) -> str:
    digest = hmac.new(bytes.fromhex(secret_hex), window.to_bytes(8, "big"), hashlib.sha256).digest()
    return digest[:8].hex()


def sign_url(server: str, code: str) -> str:
    """What the QR code opens: the KnightQuest web app, told which sign was scanned."""
    return f"{server.rstrip('/')}/app/#tag={code}"


# ---------------------------------------------------------------------------
# QR code, drawn as SVG from the qrcode library's grid of modules.

def qr_svg(text: str) -> str:
    import qrcode  # sudo apt install -y python3-qrcode

    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    qr.add_data(text)
    qr.make(fit=True)
    return matrix_to_svg(qr.get_matrix())


def matrix_to_svg(matrix: list[list[bool]]) -> str:
    """One path, one rectangle per run of dark modules in each row. The grid includes the quiet zone."""
    size = len(matrix)
    runs = []
    for y, row in enumerate(matrix):
        x = 0
        while x < size:
            if not row[x]:
                x += 1
                continue
            start = x
            while x < size and row[x]:
                x += 1
            runs.append(f"M{start} {y}h{x - start}v1h-{x - start}z")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
        f'<rect width="{size}" height="{size}" fill="#fff"/><path fill="#000" d="{"".join(runs)}"/></svg>'
    )


# ---------------------------------------------------------------------------
# The KnightQuest server.

def clock_offset(headers, sent: float, received: float) -> float | None:
    """The server's time minus this Pi's, from one reply. Prefers the server's own X-KQ-Time:
    behind a public link, Cloudflare replaces the Date header with its own time, and the codes
    have to match the server's clock, not Cloudflare's."""
    middle = (sent + received) / 2
    try:
        return float(headers["X-KQ-Time"]) - middle
    except (KeyError, TypeError, ValueError):
        pass
    date = headers.get("Date")
    if date:
        # The Date header has whole seconds, so aim for the middle of that second.
        return email.utils.parsedate_to_datetime(date).timestamp() + 0.5 - middle
    return None


class Server:
    """Talks to the KnightQuest server and keeps this Pi's clock in step with it.

    A Pi has no clock battery, so without internet its time can be way off.
    The codes depend on the time, so we use the server's clock instead
    (from every reply).
    """

    def __init__(self, base: str, ap_key: str):
        self.base = base.rstrip("/")
        self.ap_key = ap_key
        self.clock_offset = 0.0  # server time minus this Pi's time, in seconds
        self.ok = False
        self.message = "connecting"

    def now(self) -> float:
        return time.time() + self.clock_offset

    def call(self, path: str, body: dict | None = None):
        request = urllib.request.Request(
            self.base + path,
            data=None if body is None else json.dumps(body).encode(),
            method="GET" if body is None else "POST",
            headers={"Content-Type": "application/json", "X-AP-Key": self.ap_key, "User-Agent": "KnightQuest-sign"},
        )
        sent = time.time()
        with urllib.request.urlopen(request, timeout=8) as response:
            received = time.time()
            data = json.loads(response.read() or b"null")
            offset = clock_offset(response.headers, sent, received)
        # Ignore jitter under 2 s so the code doesn't flicker at a window boundary.
        if offset is not None and abs(offset - self.clock_offset) > 2:
            self.clock_offset = offset
        return data


# ---------------------------------------------------------------------------
# Bluetooth beacon (best effort).

class Beacon:
    """Broadcasts the current code as a Bluetooth LE advertisement.

    The advertisement carries manufacturer data for company ID 0xFFFF (reserved
    for testing): "KQ" followed by the 8-byte code, plus the short name
    "KQ-<room>" so it's easy to find in a scanner app. Needs sudo without a
    password, which is the default for the main user on Raspberry Pi OS.
    """

    INSTANCE = "1"

    def __init__(self, label: str, enabled: bool):
        self.name = ("KQ-" + label.replace(" ", ""))[:8]
        self.enabled = enabled
        self.method: str | None = None
        self.status = "starting" if enabled else "off (started with --no-bluetooth)"

    @staticmethod
    def advertising_data(code: str, name: str, with_flags: bool) -> bytes:
        def field(kind: int, data: bytes) -> bytes:
            return bytes([len(data) + 1, kind]) + data

        parts = []
        if with_flags:
            parts.append(field(0x01, b"\x06"))  # LE general discoverable, no classic Bluetooth
        parts.append(field(0xFF, b"\xff\xff" + b"KQ" + bytes.fromhex(code)))  # manufacturer data
        parts.append(field(0x09, name.encode("ascii", "replace")))  # complete local name
        return b"".join(parts)

    def _sudo(self, *command: str) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(["sudo", "-n", *command], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired) as err:
            return subprocess.CompletedProcess(command, 1, "", str(err))

    def _worked(self, result: subprocess.CompletedProcess) -> bool:
        output = (result.stdout + result.stderr).lower()
        if "password is required" in output:
            self.enabled = False
            self.status = "off (sudo wants a password: run 'sudo -v', then start the sign again)"
            return False
        return result.returncode == 0 and "fail" not in output and "can't" not in output

    def update(self, code: str) -> None:
        if not self.enabled:
            return
        if not sys.platform.startswith("linux"):
            self.enabled = False
            self.status = "off (broadcasting needs Linux, such as Raspberry Pi OS)"
            return

        if self.method in (None, "btmgmt") and shutil.which("btmgmt"):
            if self.method is None:
                self._sudo("btmgmt", "power", "on")
            self._sudo("btmgmt", "rm-adv", self.INSTANCE)
            data = self.advertising_data(code, self.name, with_flags=False).hex()
            if self._worked(self._sudo("btmgmt", "add-adv", "-d", data, self.INSTANCE)):
                self.method, self.status = "btmgmt", f"on, broadcasting as {self.name}"
                return
            if not self.enabled:
                return

        if self.method in (None, "hcitool") and shutil.which("hcitool"):
            hci = ("hcitool", "-i", "hci0", "cmd", "0x08")
            self._sudo("hciconfig", "hci0", "up")
            self._sudo(*hci, "0x000a", "00")  # advertising off while it changes
            # Every 100 ms (0x00a0), non-connectable (type 3), on all three channels (7).
            self._sudo(*hci, "0x0006", "a0", "00", "a0", "00", "03", "00", "00",
                       "00", "00", "00", "00", "00", "00", "07", "00")
            data = self.advertising_data(code, self.name, with_flags=True)
            payload = [len(data)] + list(data) + [0] * (31 - len(data))
            if (self._worked(self._sudo(*hci, "0x0008", *[f"{b:02x}" for b in payload]))
                    and self._worked(self._sudo(*hci, "0x000a", "01"))):
                self.method, self.status = "hcitool", f"on, broadcasting as {self.name}"
                return
            if not self.enabled:
                return

        self.enabled = False
        self.status = "off (couldn't start it; the QR code still works)"

    def stop(self) -> None:
        if self.method == "btmgmt":
            self._sudo("btmgmt", "rm-adv", self.INSTANCE)
        elif self.method == "hcitool":
            self._sudo("hcitool", "-i", "hci0", "cmd", "0x08", "0x000a", "00")


# ---------------------------------------------------------------------------
# The sign itself.

class Sign:
    def __init__(self, server: Server, info: dict, beacon: Beacon):
        self.server = server
        self.info = info
        self.beacon = beacon
        self.window_seconds = int(info["window_seconds"])
        self.window: int | None = None
        self.code = ""
        self.svg = ""
        self.lock = threading.Lock()

    def tick(self) -> None:
        window = int(self.server.now() // self.window_seconds)
        if window == self.window:
            return
        code = ephemeral_id(self.info["secret"], window)
        svg = qr_svg(sign_url(self.server.base, code))
        with self.lock:
            self.window, self.code, self.svg = window, code, svg
        self.beacon.update(code)
        print(f"{time.strftime('%H:%M:%S')}  new code {code}   Bluetooth: {self.beacon.status}", flush=True)

    def state(self) -> dict:
        with self.lock:
            code = self.code
        return {
            "code": code,
            "url": sign_url(self.server.base, code),
            "seconds_left": round(self.window_seconds - self.server.now() % self.window_seconds, 1),
            "window_seconds": self.window_seconds,
            "label": self.info["label"],
            "name": self.info["name"],
            "building": self.info["building"],
            "floor_name": self.info["floor_name"],
            "hardware_id": self.info["hardware_id"],
            "bluetooth": self.beacon.status,
            "server_ok": self.server.ok,
            "server_message": self.server.message,
        }


def ticker_loop(sign: Sign) -> None:
    while True:
        try:
            sign.tick()
        except Exception as err:  # keep the sign alive whatever happens
            print(f"Couldn't update the code: {err}", file=sys.stderr, flush=True)
        time.sleep(0.5)


def heartbeat_loop(sign: Sign, access_point_id: str) -> None:
    server = sign.server
    while True:
        try:
            server.call("/telemetry", {"access_point_id": access_point_id,
                                       "readings": [{"hardware_id": sign.info["hardware_id"]}]})
            server.ok, server.message = True, "connected"
        except urllib.error.HTTPError as err:
            server.ok, server.message = False, f"refused the check-in ({err.code})"
        except (urllib.error.URLError, OSError):
            server.ok, server.message = False, "can't reach the server"
        time.sleep(HEARTBEAT_SECONDS)


# ---------------------------------------------------------------------------
# The sign page, shown full screen on the Pi's display.

SIGN_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>KnightQuest sign</title>
<style>
  :root { --brand: #4b2a8a; --ink: #1c1a22; --muted: #676374; --line: #e1dde9; --ok: #16864a; --bad: #c42c3e; }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; }
  body {
    display: flex; flex-direction: column; background: #f4f3f7; color: var(--ink); cursor: none;
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  }
  header {
    display: flex; justify-content: space-between; align-items: center; gap: 2vw;
    padding: 2.2vh 4vw; background: var(--brand); color: #fff; font-size: clamp(14px, 2.6vh, 30px);
  }
  .brand { display: flex; align-items: center; gap: 0.6em; font-weight: 750; letter-spacing: -0.01em; }
  .brand svg { width: 1.5em; height: 1.5em; }
  main {
    flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) auto;
    align-items: center; gap: 4vw; padding: 3vh 5vw;
  }
  .kicker { text-transform: uppercase; letter-spacing: 0.14em; font-weight: 700; color: var(--brand); font-size: clamp(14px, 3vh, 34px); }
  .label { font-size: clamp(64px, 25vh, 320px); font-weight: 800; line-height: 0.95; letter-spacing: -0.03em; overflow-wrap: anywhere; }
  .name { margin-top: 1vh; font-size: clamp(20px, 5vh, 60px); font-weight: 650; }
  .where { margin-top: 0.6vh; font-size: clamp(14px, 3vh, 34px); color: var(--muted); }
  .qr-card {
    padding: 2.4vh; border-radius: 2.4vh; background: #fff; text-align: center;
    box-shadow: 0 1px 2px rgb(30 15 60 / 8%), 0 10px 30px rgb(30 15 60 / 10%);
  }
  .qr-card img { display: block; width: min(54vh, 40vw); height: min(54vh, 40vw); }
  .qr-card p { margin: 1.6vh 0 0; font-weight: 650; font-size: clamp(14px, 2.8vh, 32px); }
  footer { padding: 0 5vw 3vh; }
  .bar { height: 1.2vh; min-height: 6px; border-radius: 99px; overflow: hidden; background: var(--line); }
  .bar span { display: block; height: 100%; width: 100%; background: var(--brand); transition: width 1s linear; }
  .bar span.jump { transition: none; }
  .meta {
    display: flex; flex-wrap: wrap; justify-content: space-between; gap: 1vh 3vw; margin-top: 1.4vh;
    color: var(--muted); font-size: clamp(12px, 2.2vh, 26px);
  }
  .meta strong, code { color: var(--ink); }
  code { font-family: ui-monospace, Menlo, Consolas, monospace; }
  .dot { display: inline-block; width: 0.6em; height: 0.6em; margin-right: 0.4em; border-radius: 50%; background: var(--ok); }
  .dot.off { background: var(--bad); }
  @media (orientation: portrait) {
    main { grid-template-columns: 1fr; justify-items: center; text-align: center; }
    .qr-card img { width: min(70vw, 42vh); height: min(70vw, 42vh); }
  }
</style>
</head>
<body>
<header>
  <div class="brand">
    <svg viewBox="0 0 64 64" aria-hidden="true">
      <path fill="#fff" fill-opacity=".9" d="M32 3 7 11.5V30c0 15.6 10.7 26.6 25 31 14.3-4.4 25-15.4 25-31V11.5L32 3z"/>
      <path fill="#f2b631" d="M32 14 43 44l-11-6.5L21 44 32 14z"/>
    </svg>
    KnightQuest
  </div>
  <div id="where"></div>
</header>
<main>
  <section>
    <div class="kicker">Room</div>
    <div class="label" id="label">&nbsp;</div>
    <div class="name" id="name"></div>
    <div class="where" id="building"></div>
  </section>
  <div class="qr-card">
    <img id="qr" alt="QR code for this room">
    <p>Scan with your phone camera to find your way</p>
  </div>
</main>
<footer>
  <div class="bar"><span id="bar"></span></div>
  <div class="meta">
    <span>New code in <strong id="left">&ndash;</strong> &middot; <code id="code"></code></span>
    <span><span class="dot" id="bt-dot"></span>Bluetooth <span id="bt"></span></span>
    <span><span class="dot" id="server-dot"></span>Server <span id="server"></span></span>
  </div>
</footer>
<script>
  const $ = (id) => document.getElementById(id);
  let shownCode = "";
  let lastWidth = 0;
  async function refresh() {
    try {
      const s = await (await fetch("state.json", { cache: "no-store" })).json();
      $("label").textContent = s.label;
      $("name").textContent = s.name;
      $("building").textContent = s.building + " \\u00b7 " + s.floor_name;
      $("where").textContent = s.hardware_id;
      if (s.code !== shownCode) {
        $("qr").src = "qr.svg?code=" + s.code;
        $("code").textContent = s.code.match(/.{4}/g).join(" ");
        shownCode = s.code;
      }
      $("left").textContent = Math.ceil(s.seconds_left) + " s";
      const width = (100 * s.seconds_left) / s.window_seconds;
      $("bar").classList.toggle("jump", width > lastWidth);
      $("bar").style.width = width + "%";
      lastWidth = width;
      const btOn = s.bluetooth.startsWith("on");
      $("bt").textContent = s.bluetooth;
      $("bt-dot").classList.toggle("off", !btOn);
      $("server").textContent = s.server_message;
      $("server-dot").classList.toggle("off", !s.server_ok);
    } catch (err) {
      $("server").textContent = "sign program stopped";
      $("server-dot").classList.add("off");
    }
  }
  refresh();
  setInterval(refresh, 1000);
</script>
</body>
</html>
"""


def make_handler(sign: Sign):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            if path == "/":
                self._send(200, "text/html; charset=utf-8", SIGN_PAGE.encode())
            elif path == "/state.json":
                self._send(200, "application/json", json.dumps(sign.state()).encode())
            elif path == "/qr.svg":
                with sign.lock:
                    svg = sign.svg
                self._send(200, "image/svg+xml", svg.encode())
            else:
                self._send(404, "text/plain", b"Not found")

        def _send(self, status: int, kind: str, body: bytes):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # keep the terminal for the code changes
            pass

    return Handler


def open_kiosk(url: str):
    browser = shutil.which("chromium-browser") or shutil.which("chromium")
    if not browser:
        print(f"Chromium isn't installed. Open {url} in a browser and press F11 for full screen.")
        return None
    return subprocess.Popen(
        [browser, "--kiosk", "--noerrdialogs", "--disable-infobars", "--incognito",
         "--check-for-update-interval=31536000", "--user-data-dir=/tmp/knightquest-sign", url],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


# ---------------------------------------------------------------------------
# Remembering the last server, so the sign starts with one short command.

def load_settings() -> dict:
    try:
        saved = json.loads(SETTINGS_FILE.read_text())
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(settings: dict) -> None:
    try:
        SETTINGS_FILE.write_text(json.dumps(settings))
        SETTINGS_FILE.chmod(0o600)  # it holds the access point key
    except OSError:
        pass  # only a convenience: the sign works without it


def choose_settings(server: str | None, tag: str | None, key: str | None, saved: dict) -> tuple[str, str, str]:
    """The command line first, then what this Pi used last time, then the defaults.
    A saved key only goes with the server it was saved for."""
    same_server = server is None or server.rstrip("/") == saved.get("server")
    return (
        (server or saved.get("server") or "").rstrip("/"),
        tag or saved.get("tag") or DEFAULT_TAG,
        key or (saved.get("key") if same_server else None) or DEFAULT_KEY,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="KnightQuest smart room sign for a Raspberry Pi.")
    parser.add_argument("--server", help="the KnightQuest server, e.g. http://192.168.1.23:8000 "
                        "(needed the first time; after that it uses the last one)")
    parser.add_argument("--tag", help=f"which Knights Tag this sign is (default: the last one, or {DEFAULT_TAG})")
    parser.add_argument("--key", help="access point key, as the server printed it "
                        f"(default: the last one used with this server, or {DEFAULT_KEY})")
    parser.add_argument("--kiosk", action="store_true", help="open the sign full screen in Chromium")
    parser.add_argument("--no-bluetooth", action="store_true", help="don't broadcast over Bluetooth")
    parser.add_argument("--port", type=int, default=SIGN_PORT, help="local port for the sign page")
    args = parser.parse_args()

    try:
        import qrcode  # noqa: F401
    except ImportError:
        sys.exit("The qrcode library is missing. Install it with:  sudo apt install -y python3-qrcode")

    server_url, tag, key = choose_settings(args.server, args.tag, args.key, load_settings())
    if not server_url:
        sys.exit("The first time, give the KnightQuest server's address, for example:\n"
                 "  python3 knightquest_sign.py --server http://192.168.1.23:8000 --kiosk")

    server = Server(server_url, key)
    try:
        info = server.call(f"/dev/tags/{urllib.parse.quote(tag)}/provision")
    except urllib.error.HTTPError as err:
        try:
            detail = json.loads(err.read() or b"{}").get("detail")
        except ValueError:
            detail = None
        if err.code == 401:
            sys.exit("The server didn't accept the access point key. Use the --key the server printed.")
        if err.code == 404 and detail == "Tag not found":
            sys.exit(f"The server has no tag called {tag}.")
        if err.code == 404:
            sys.exit("The server isn't in dev mode, so it can't set up a sign. Start it with tools/demo_server.py.")
        sys.exit(f"The server refused ({err.code}): {detail}")
    except (urllib.error.URLError, OSError) as err:
        reason = getattr(err, "reason", err)
        sys.exit(f"Couldn't reach {server_url} ({reason}).\n"
                 "Is the demo server running? This Pi needs the same Wi-Fi as it, or internet for a public link.")
    server.ok, server.message = True, "connected"
    save_settings({"server": server.base, "tag": tag, "key": key})

    beacon = Beacon(info["label"], enabled=not args.no_bluetooth)
    sign = Sign(server, info, beacon)
    sign.tick()

    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(sign))
    except OSError:
        beacon.stop()
        sys.exit(f"Port {args.port} is busy. Is the sign already running? (Or pick another with --port.)")
    page = f"http://127.0.0.1:{args.port}/"
    threading.Thread(target=ticker_loop, args=(sign,), daemon=True).start()
    threading.Thread(target=heartbeat_loop, args=(sign, f"PI-{socket.gethostname()[:30]}"), daemon=True).start()

    drift = server.clock_offset
    print(f"\nKnightQuest sign for {info['name']} ({info['hardware_id']})")
    print(f"  Server:     {server.base}")
    print(f"  Clock:      {'in step with the server' if abs(drift) < 2 else f'{abs(drift):.0f} s off, using the server clock instead'}")
    print(f"  Codes:      change every {sign.window_seconds} s")
    print(f"  Bluetooth:  {beacon.status}")
    print(f"  Sign page:  {page}")
    kiosk = open_kiosk(page) if args.kiosk else None
    if not args.kiosk:
        print("  Add --kiosk to open it full screen on this Pi's display.")
    print("  Next time:  python3 knightquest_sign.py --kiosk   (it remembers this server)")
    print("Press Ctrl+C to stop.\n", flush=True)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping the sign...")
    finally:
        beacon.stop()
        if kiosk:
            kiosk.terminate()
        httpd.server_close()


if __name__ == "__main__":
    main()
