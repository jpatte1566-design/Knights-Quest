"""Pretend to be the campus Wi-Fi access points reporting which Knights Tags they hear.

Fills the admin dashboard with live-looking data for a demo:
  * most tags report in with a healthy battery,
  * one tag reports a low battery,
  * two tags never report, so they show up as alerts.

With the server running:
    .venv\\Scripts\\python tools\\simulate_access_points.py          report once
    .venv\\Scripts\\python tools\\simulate_access_points.py --loop   keep reporting every 30 s (Ctrl+C to stop)
"""
import argparse
import json
import random
import sys
import time
import urllib.error
import urllib.request


def call(base_url, path, method="GET", body=None, headers=None):
    request = urllib.request.Request(
        base_url + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read() or b"null")


def main():
    parser = argparse.ArgumentParser(description="Send fake access-point reports to the KnightQuest server.")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="server address")
    parser.add_argument("--key", default="ap-demo-key", help="access point key (KQ_AP_KEYS on the server)")
    parser.add_argument("--loop", action="store_true", help="keep reporting until stopped")
    parser.add_argument("--every", type=int, default=30, help="seconds between reports with --loop")
    args = parser.parse_args()

    # Logging in as the demo admin is only to get the tag list. A real access
    # point would already be configured with the tags near it.
    token = call(args.url, "/auth/login", "POST", {"username": "admin1"})["access_token"]
    tags = call(args.url, "/admin/tags", headers={"Authorization": f"Bearer {token}"})

    rng = random.Random(7)  # same "broken" tags every run
    silent = {t["hardware_id"] for t in rng.sample(tags, 2)}
    low_battery = rng.choice([t for t in tags if t["hardware_id"] not in silent])["hardware_id"]
    battery = {t["hardware_id"]: rng.randint(55, 100) for t in tags}
    battery[low_battery] = 12

    while True:
        by_access_point = {}
        for tag in tags:
            if tag["hardware_id"] in silent:
                continue
            by_access_point.setdefault(f"AP-FLOOR-{tag['floor_level']}", []).append({
                "hardware_id": tag["hardware_id"],
                "rssi": random.randint(-85, -55),
                "battery_percent": battery[tag["hardware_id"]],
            })
        for access_point, readings in sorted(by_access_point.items()):
            result = call(args.url, "/telemetry", "POST",
                          {"access_point_id": access_point, "readings": readings}, {"X-AP-Key": args.key})
            print(f"{access_point}: reported {result['updated']} tags")
        print(f"Not reporting (will show as alerts): {', '.join(sorted(silent))}. Low battery: {low_battery}.")
        if not args.loop:
            break
        time.sleep(args.every)


if __name__ == "__main__":
    try:
        main()
    except urllib.error.URLError as err:
        sys.exit(f"Couldn't reach the server ({err.reason}). Is it running?")
    except KeyboardInterrupt:
        pass
