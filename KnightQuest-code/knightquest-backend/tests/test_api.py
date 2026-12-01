import time

from app import config, tag_crypto
from app.database import SessionLocal
from app.models import Tag
from app.routers import auth_routes


def room_id(client, headers, number):
    rooms = client.get("/search", params={"q": number}, headers=headers).json()
    return next(r for r in rooms if r["number"] == number)["id"]


def broadcast(client, admin, hardware_id):
    return client.get(f"/dev/tags/{hardware_id}/broadcast", headers=admin).json()["broadcast_id"]


# ---- Login --------------------------------------------------------------------

def test_login_and_me(client, student):
    assert client.get("/auth/me", headers=student).json()["username"] == "student1"


def test_unknown_user_and_missing_token(client):
    assert client.post("/auth/login", json={"username": "nobody"}).status_code == 401
    assert client.get("/search", params={"q": "101"}).status_code == 401
    assert client.get("/search", params={"q": "101"}, headers={"Authorization": "Bearer junk.token"}).status_code == 401


def test_bad_username_rejected_by_validation(client):
    assert client.post("/auth/login", json={"username": "x'; DROP TABLE users;--"}).status_code == 422


def test_admin_needs_the_password_once_one_is_set(client, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "test-only-password")
    monkeypatch.setattr(auth_routes, "WRONG_PASSWORD_DELAY_S", 0)
    assert client.post("/auth/login", json={"username": "student1"}).status_code == 200  # students need none
    for attempt in ({"username": "admin1"}, {"username": "admin1", "password": "wrong-password"}):
        r = client.post("/auth/login", json=attempt)
        assert r.status_code == 401 and r.json()["password_required"] is True, attempt
    r = client.post("/auth/login", json={"username": "admin1", "password": "test-only-password"})
    assert r.status_code == 200 and r.json()["role"] == "admin"


def test_admin_needs_no_password_when_none_is_set(client):
    assert config.ADMIN_PASSWORD == ""
    assert client.post("/auth/login", json={"username": "admin1"}).status_code == 200


def test_replies_carry_the_servers_clock(client):
    # The Pi sign keeps its codes in step with this, even through the Cloudflare tunnel.
    assert abs(float(client.get("/health").headers["X-KQ-Time"]) - time.time()) < 5


# ---- Map and search -------------------------------------------------------------

def test_search_puts_exact_number_first(client, student):
    rooms = client.get("/search", params={"q": "20"}, headers=student).json()
    assert rooms and all("20" in r["number"] or "20" in r["name"] for r in rooms)
    assert client.get("/search", params={"q": "lab"}, headers=student).json()[0]["number"] == "209"


def test_campus_map(client, student):
    campus_id = client.get("/institutions", headers=student).json()[0]["campuses"][0]["id"]
    m = client.get(f"/campuses/{campus_id}/map", headers=student).json()
    assert len(m["buildings"][0]["floors"]) == 2
    assert len(m["rooms"]) == 20
    assert any(e["kind"] == "stairs" for e in m["edges"])


# ---- Routing --------------------------------------------------------------------

def test_route_between_floors_uses_stairs_and_offers_elevator(client, student):
    body = {"from_room_id": room_id(client, student, "101"), "to_room_id": room_id(client, student, "205")}
    r = client.post("/routes", json=body, headers=student)
    assert r.status_code == 200, r.text
    routes = r.json()["routes"]
    best = " | ".join(s["instruction"] for s in routes[0]["steps"])
    assert "Take the stairs up to Floor 2" in best
    assert best.endswith("You have arrived at Room 205")
    assert any("elevator" in s["instruction"] for alt in routes[1:] for s in alt["steps"]), "expected an elevator alternate"
    assert routes[0]["distance_m"] <= routes[1]["distance_m"]


def test_accessible_route_never_uses_stairs(client, student):
    body = {"from_room_id": room_id(client, student, "101"), "to_room_id": room_id(client, student, "205"),
            "accessible_only": True}
    routes = client.post("/routes", json=body, headers=student).json()["routes"]
    for route in routes:
        assert all(p["kind"] != "stairs" for p in route["path"])
        assert any("elevator" in s["instruction"] for s in route["steps"])


def test_same_floor_route_has_turns(client, student):
    body = {"from_room_id": room_id(client, student, "101"), "to_room_id": room_id(client, student, "106"), "alternates": 0}
    steps = client.post("/routes", json=body, headers=student).json()["routes"][0]["steps"]
    assert "turn" in steps[0]["instruction"]
    assert all(not s["floor_change"] for s in steps)


def test_route_needs_exactly_one_start(client, student):
    assert client.post("/routes", json={"to_room_id": 1}, headers=student).status_code == 422


def test_steps_cover_the_path_in_order(client, student):
    """The web app highlights each step on the map using start_index/end_index."""
    body = {"from_room_id": room_id(client, student, "101"), "to_room_id": room_id(client, student, "205")}
    for route in client.post("/routes", json=body, headers=student).json()["routes"]:
        steps, path = route["steps"], route["path"]
        assert steps[0]["start_index"] == 0
        assert steps[-1]["maneuver"] == "arrive" and steps[-1]["end_index"] == len(path) - 1
        for before, after in zip(steps, steps[1:]):
            assert after["start_index"] == before["end_index"]
        for step in steps:
            assert path[step["start_index"]]["floor_level"] == step["floor_level"]
            if step["floor_change"]:
                assert step["maneuver"] in ("stairs", "elevator")
                assert path[step["end_index"]]["floor_level"] == step["to_floor_level"] != step["floor_level"]


# ---- Locating -------------------------------------------------------------------

def test_locate_from_tags(client, student, admin):
    readings = [
        {"broadcast_id": broadcast(client, admin, "KT-SH-2-R205"), "rssi": -52},
        {"broadcast_id": broadcast(client, admin, "KT-SH-2-R206"), "rssi": -75},
        {"broadcast_id": broadcast(client, admin, "KT-SH-1-R105"), "rssi": -88},  # floor below, faint
    ]
    r = client.post("/locate", json={"readings": readings}, headers=student)
    assert r.status_code == 200, r.text
    loc = r.json()
    assert loc["floor_level"] == 2
    assert loc["confidence"] == "high"
    assert loc["tags_used"] == 2

    # And route from where we are.
    body = {"from_node_id": loc["node_id"], "to_room_id": room_id(client, student, "209")}
    assert client.post("/routes", json=body, headers=student).status_code == 200


def test_fake_and_replayed_tag_ids_rejected(client, student):
    fake = {"readings": [{"broadcast_id": "0123456789abcdef", "rssi": -50}]}
    assert client.post("/locate", json=fake, headers=student).status_code == 422

    with SessionLocal() as db:
        tag = db.query(Tag).filter(Tag.hardware_id == "KT-SH-1-R101").one()
        old = tag_crypto.ephemeral_id(tag.secret, tag_crypto.current_window() - 3)
    replay = {"readings": [{"broadcast_id": old, "rssi": -50}]}
    assert client.post("/locate", json=replay, headers=student).status_code == 422


def campus_map(client, headers):
    campus_id = client.get("/institutions", headers=headers).json()[0]["campuses"][0]["id"]
    return client.get(f"/campuses/{campus_id}/map", headers=headers).json()


def test_simulated_scan_locates_you_where_you_stand(client, student):
    m = campus_map(client, student)
    room = next(r for r in m["rooms"] if r["number"] == "205")
    node = next(n for n in m["nodes"] if n["id"] == room["node_id"])
    scan = client.post("/dev/simulate-scan", json={"floor_id": node["floor_id"], "x": node["x"], "y": node["y"]},
                       headers=student)
    assert scan.status_code == 200, scan.text
    readings = scan.json()["readings"]
    assert readings and readings == sorted(readings, key=lambda r: r["rssi"], reverse=True)
    loc = client.post("/locate", json={"readings": readings}, headers=student).json()
    assert loc["node_id"] == room["node_id"] and loc["confidence"] == "high"

    # Standing in the hallway 30 m along floor 1 snaps to that hallway point.
    floor1 = next(f["id"] for f in m["buildings"][0]["floors"] if f["level"] == 1)
    readings = client.post("/dev/simulate-scan", json={"floor_id": floor1, "x": 30, "y": 0},
                           headers=student).json()["readings"]
    assert client.post("/locate", json={"readings": readings}, headers=student).json()["label"] == "Floor 1 hallway 30 m"

    # Far outside the building, no tags are in range.
    far = client.post("/dev/simulate-scan", json={"floor_id": floor1, "x": 5000, "y": 5000}, headers=student)
    assert far.json()["readings"] == []


def test_disabled_tag_is_not_trusted(client, student, admin):
    bid = broadcast(client, admin, "KT-SH-1-R102")
    client.post("/admin/tags/KT-SH-1-R102/enabled", params={"enabled": False}, headers=admin)
    try:
        r = client.post("/locate", json={"readings": [{"broadcast_id": bid, "rssi": -50}]}, headers=student)
        assert r.status_code == 422
    finally:
        client.post("/admin/tags/KT-SH-1-R102/enabled", params={"enabled": True}, headers=admin)


# ---- Admin, telemetry, feedback ---------------------------------------------------

def test_admin_only(client, student):
    assert client.get("/admin/tags", headers=student).status_code == 403
    assert client.get("/dev/tags/KT-SH-1-R101/broadcast", headers=student).status_code == 403


def test_telemetry_marks_tags_online(client, admin):
    reading = {"access_point_id": "AP-SH-1", "readings": [{"hardware_id": "KT-SH-1-R103", "rssi": -60, "battery_percent": 12}]}
    assert client.post("/telemetry", json=reading, headers={"X-AP-Key": "wrong"}).status_code == 401
    r = client.post("/telemetry", json=reading, headers={"X-AP-Key": "ap-demo-key"})
    assert r.status_code == 202 and r.json()["updated"] == 1

    tags = {t["hardware_id"]: t for t in client.get("/admin/tags", headers=admin).json()}
    assert tags["KT-SH-1-R103"]["status"] == "online"
    assert tags["KT-SH-1-R103"]["low_battery"] is True
    assert tags["KT-SH-1-R103"]["last_seen"].endswith(("Z", "+00:00")), "times must say they're UTC"
    assert tags["KT-SH-1-R104"]["status"] == "never_seen"


def test_feedback_flow(client, student, admin):
    r = client.post("/feedback", json={"category": "wrong_directions", "message": "Route to 205 said left, it's right"},
                    headers=student)
    assert r.status_code == 201
    fid = r.json()["id"]
    listed = next(f for f in client.get("/admin/feedback", headers=admin).json() if f["id"] == fid)
    assert listed["created_at"].endswith(("Z", "+00:00")), "times must say they're UTC"
    assert client.post(f"/admin/feedback/{fid}/resolve", headers=admin).json()["status"] == "resolved"


# ---- Room signs (the Raspberry Pi demo) -------------------------------------------

def tag_secret(hardware_id):
    with SessionLocal() as db:
        return db.query(Tag).filter(Tag.hardware_id == hardware_id).one().secret


def sign_code(hardware_id, windows_ago=0):
    return tag_crypto.ephemeral_id(tag_secret(hardware_id), tag_crypto.current_window() - windows_ago)


def test_scanning_a_sign_puts_you_at_that_room(client, student):
    r = client.post("/locate/sign", json={"code": sign_code("KT-SH-1-R101")}, headers=student)
    assert r.status_code == 200, r.text
    assert r.json()["label"] == "Room 101" and r.json()["confidence"] == "high"
    # A sign whose clock runs a little fast still works.
    ahead = client.post("/locate/sign", json={"code": sign_code("KT-SH-1-R101", -1)}, headers=student)
    assert ahead.status_code == 200


def test_photographed_or_fake_sign_codes_are_rejected(client, student):
    old = client.post("/locate/sign", json={"code": sign_code("KT-SH-1-R101", 3)}, headers=student)
    assert old.status_code == 422 and "old" in old.json()["detail"]
    fake = client.post("/locate/sign", json={"code": "0123456789abcdef"}, headers=student)
    assert fake.status_code == 422 and "isn't a current" in fake.json()["detail"]


def test_switched_off_sign_is_rejected(client, student, admin):
    client.post("/admin/tags/KT-SH-2-R203/enabled", params={"enabled": False}, headers=admin)
    try:
        r = client.post("/locate/sign", json={"code": sign_code("KT-SH-2-R203")}, headers=student)
        assert r.status_code == 422 and "switched off" in r.json()["detail"]
    finally:
        client.post("/admin/tags/KT-SH-2-R203/enabled", params={"enabled": True}, headers=admin)


def test_pi_setup_needs_the_access_point_key(client):
    path = "/dev/tags/KT-SH-1-R101/provision"
    assert client.get(path).status_code == 422  # no key at all
    assert client.get(path, headers={"X-AP-Key": "wrong"}).status_code == 401
    info = client.get(path, headers={"X-AP-Key": "ap-demo-key"}).json()
    assert info["secret"] == tag_secret("KT-SH-1-R101")
    assert info["label"] == "101" and info["floor_name"] == "Floor 1"


def test_pi_program_download(client):
    r = client.get("/dev/pi/knightquest_sign.py")
    assert r.status_code == 200 and "def ephemeral_id" in r.text


def test_tag_heartbeat_without_signal_strength(client, admin):
    r = client.post("/telemetry", json={"access_point_id": "PI-test", "readings": [{"hardware_id": "KT-SH-1-R106"}]},
                    headers={"X-AP-Key": "ap-demo-key"})
    assert r.status_code == 202
    tag = next(t for t in client.get("/admin/tags", headers=admin).json() if t["hardware_id"] == "KT-SH-1-R106")
    assert tag["status"] == "online" and tag["last_rssi"] is None and tag["last_access_point"] == "PI-test"


# ---- Web app ----------------------------------------------------------------------

def test_web_app_is_served(client):
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 307 and home.headers["location"] == "/app/"
    page = client.get("/app/")
    assert page.status_code == 200 and "KnightQuest" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    for name in ("app", "api", "map", "editor", "schedule", "help", "ui", "admin", "dom"):
        script = client.get(f"/app/js/{name}.js")
        assert script.status_code == 200 and "javascript" in script.headers["content-type"], name
