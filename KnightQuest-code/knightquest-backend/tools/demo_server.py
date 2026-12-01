"""Start KnightQuest so your phone and Raspberry Pi can reach it over Wi-Fi.

    .venv\\Scripts\\python tools\\demo_server.py            people on this Wi-Fi
    .venv\\Scripts\\python tools\\demo_server.py --online   also a public link anyone can open

Prints the address to open on your phone and the commands to run on the Pi.
Uses demo-friendly timings: sign codes change every 60 seconds, and a tag shows
as offline 90 seconds after it stops checking in. Press Ctrl+C to stop.

--online also puts the site on the internet through a free Cloudflare quick tunnel
(tools/cloudflared/cloudflared.exe, or cloudflared on your PATH). Anyone with the
link can reach the login page, so it asks for an admin password first, and swaps
the keys written in the code (which anyone can read) for random ones.
"""
import argparse
import getpass
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLOUDFLARED = ROOT / "tools" / "cloudflared" / "cloudflared.exe"

# cloudflared prints the new link in a box:  INF |  https://three-random-words.trycloudflare.com  |
PUBLIC_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
MIN_PASSWORD_LENGTH = 10

# Keys whose defaults are written in app/config.py, so they're no secret.
CODE_DEFAULTS = {"KQ_SECRET_KEY": "dev-only-change-me", "KQ_AP_KEYS": "ap-demo-key"}


def lan_addresses() -> list[str]:
    """This computer's IPv4 addresses on the local network, most likely one first."""
    found = []
    try:
        # Ask which address would be used to reach the outside world. A UDP
        # "connect" just picks a route; it doesn't send anything.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 80))
            found.append(probe.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = info[4][0]
            if address not in found and not address.startswith("127."):
                found.append(address)
    except OSError:
        pass
    return found


def password_problem(password: str) -> str | None:
    """What's wrong with this admin password for a public link, or None if it will do."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    return None


def admin_password() -> str:
    """The admin password from KQ_ADMIN_PASSWORD, or typed in twice without showing it."""
    password = os.environ.get("KQ_ADMIN_PASSWORD", "")
    if password:
        problem = password_problem(password)
        if problem:
            sys.exit(f"KQ_ADMIN_PASSWORD is too short for a public link. {problem}")
        return password
    if not sys.stdin.isatty():
        sys.exit("Set KQ_ADMIN_PASSWORD, or run this in a terminal so it can ask you for an admin password.")
    print("Anyone with the public link can reach the login page, so admin1 needs a password.")
    while True:
        password = getpass.getpass(f"Choose an admin password ({MIN_PASSWORD_LENGTH}+ characters, hidden as you type): ")
        problem = password_problem(password)
        if problem:
            print(problem)
        elif getpass.getpass("Type it again: ") != password:
            print("Those didn't match. Try again.")
        else:
            return password


def use_fresh_key(name: str, fresh: str) -> str:
    """Swap a key that's still the default from the code for a fresh one. A key you set yourself stays."""
    if os.environ.get(name, CODE_DEFAULTS[name]) == CODE_DEFAULTS[name]:
        os.environ[name] = fresh
    return os.environ[name]


def find_cloudflared() -> str | None:
    return str(CLOUDFLARED) if CLOUDFLARED.exists() else shutil.which("cloudflared")


def port_in_use(port: int) -> bool:
    """Is a server already answering on this port on this laptop? Windows would still let this one
    start, but requests to 127.0.0.1, the public link's included, would go to the other server."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def keep_awake() -> bool:
    """Ask Windows not to sleep while this runs (the screen can still turn off). Ends when the server stops."""
    if sys.platform != "win32":
        return False
    import ctypes

    set_state = ctypes.windll.kernel32.SetThreadExecutionState
    set_state.argtypes, set_state.restype = [ctypes.c_uint], ctypes.c_uint
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    return bool(set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED))


def pi_command(server: str, tag: str, key_option: str) -> str:
    return f"python3 knightquest_sign.py --server {server} --tag {tag}{key_option} --kiosk"


def start_tunnel(cloudflared: str, origin: str, on_link) -> subprocess.Popen:
    """Open a Cloudflare quick tunnel to origin, and call on_link(public link) once cloudflared has it."""
    tunnel = subprocess.Popen(
        [cloudflared, "tunnel", "--no-autoupdate", "--url", origin],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )

    def watch():
        link = None
        for line in tunnel.stderr:  # keep reading, or cloudflared stalls once the pipe is full
            if link:
                continue
            found = PUBLIC_URL.search(line)
            if found:
                link = found.group(0)
                on_link(link)
            elif " ERR " in line:
                print("  cloudflared: " + line.strip(), flush=True)
        if not link:
            print("\nCouldn't make a public link (is this laptop online?). The site still works on this Wi-Fi.\n",
                  flush=True)

    threading.Thread(target=watch, daemon=True).start()
    return tunnel


def main() -> None:
    parser = argparse.ArgumentParser(description="Run KnightQuest for a phone and Raspberry Pi demo.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="0.0.0.0",
                        help="0.0.0.0 (default) lets other devices on your network connect")
    parser.add_argument("--tag", default="KT-SH-1-R101", help="which Knights Tag the Pi plays (default: Room 101)")
    parser.add_argument("--window", type=int, default=60, help="seconds between sign code changes (default: 60)")
    parser.add_argument("--online", action="store_true",
                        help="also make a public link anyone can open (asks for an admin password first)")
    args = parser.parse_args()
    if port_in_use(args.port):
        sys.exit(f"Another server is already using port {args.port} on this laptop, maybe your normal "
                 f"KnightQuest server. Stop it first, or add --port {args.port + 1}.")

    # Settings must be in place before the app is imported.
    os.environ.setdefault("KQ_TAG_WINDOW_SECONDS", str(args.window))
    os.environ.setdefault("KQ_TAG_OFFLINE_AFTER_SECONDS", "90")
    os.environ.setdefault("KQ_DEV_MODE", "1")
    sys.path.insert(0, str(ROOT))

    cloudflared = None
    if args.online:
        cloudflared = find_cloudflared()
        if not cloudflared:
            sys.exit("--online needs cloudflared. Put cloudflared.exe in tools\\cloudflared\\, "
                     "or install it with:  winget install Cloudflare.cloudflared")
        os.environ["KQ_ADMIN_PASSWORD"] = admin_password()
        # Login tokens are signed with KQ_SECRET_KEY: with the default from the code, anyone
        # could sign themselves an admin login. The access point key guards the tag secrets.
        use_fresh_key("KQ_SECRET_KEY", secrets.token_urlsafe(32))
        use_fresh_key("KQ_AP_KEYS", secrets.token_urlsafe(12))
    ap_key = os.environ.get("KQ_AP_KEYS", CODE_DEFAULTS["KQ_AP_KEYS"]).split(",")[0]
    key_option = "" if ap_key == CODE_DEFAULTS["KQ_AP_KEYS"] else f" --key {ap_key}"

    addresses = lan_addresses() if args.host == "0.0.0.0" else [args.host]
    url = f"http://{addresses[0] if addresses else 'THIS-COMPUTERS-IP'}:{args.port}"
    others = [f"http://{a}:{args.port}" for a in addresses[1:]]
    admin_login = "log in as admin1 with your password" if args.online else "log in as admin1"

    print(f"""
KnightQuest demo server
-----------------------
On your phone (Safari):   {url}
Admin dashboard:          {url}   ({admin_login})

On the Raspberry Pi (open Terminal on the Pi's desktop):
  sudo apt install -y python3-qrcode
  curl -O {url}/dev/pi/knightquest_sign.py
  {pi_command(url, args.tag, key_option)}

Sign codes change every {os.environ['KQ_TAG_WINDOW_SECONDS']} s. A tag shows as offline \
{os.environ['KQ_TAG_OFFLINE_AFTER_SECONDS']} s after it stops checking in.
If Windows asks whether Python may use the network, choose Allow (private networks).""")
    if others:
        print("If that address doesn't work from your phone, try: " + ", ".join(others))
    if args.online:
        print("\nOnline: the public link appears below shortly. Only admin1 needs the password;\n"
              "everyone else logs in with the demo accounts, as before.")
    if keep_awake():
        print("This PC won't go to sleep while the server runs (the screen can still turn off).")
    print("Press Ctrl+C to stop.\n", flush=True)

    def announce(link: str) -> None:
        print(f"""
  Public link, for anyone:  {link}
  It can take up to a minute to start working (if a browser says it can't find it, wait and
  try again), and it's a new link every time.

  For a Pi on any network with internet (like your phone's hotspot in class):
    curl -O {link}/dev/pi/knightquest_sign.py
    {pi_command(link, args.tag, key_option)}
  The Pi remembers it, so after that it only needs:  python3 knightquest_sign.py --kiosk
""", flush=True)

    tunnel = None
    if cloudflared:
        origin_host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
        tunnel = start_tunnel(cloudflared, f"http://{origin_host}:{args.port}", announce)

    import uvicorn

    try:
        uvicorn.run("app.main:app", host=args.host, port=args.port)
    finally:
        if tunnel and tunnel.poll() is None:
            tunnel.terminate()


if __name__ == "__main__":
    main()
