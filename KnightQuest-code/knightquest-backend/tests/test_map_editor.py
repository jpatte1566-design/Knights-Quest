"""The admin map editor: drawing a building, keeping routes right, and the map check.

Most tests draw in "Test Annex", a throwaway building that's removed again at the
end, so Sample Hall stays exactly as the other tests expect it.
"""
import pytest

from app import tag_crypto
from app.database import SessionLocal
from app.models import Tag


def campus_id(client, headers):
    return client.get("/institutions", headers=headers).json()[0]["campuses"][0]["id"]


def editor_map(client, admin):
    r = client.get(f"/admin/campuses/{campus_id(client, admin)}/map", headers=admin)
    assert r.status_code == 200, r.text
    return r.json()


def add(client, admin, floor_id, kind, x, y, **extra):
    r = client.post("/admin/nodes", json={"floor_id": floor_id, "kind": kind, "x": x, "y": y, **extra}, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


def join(client, admin, a, b, **extra):
    r = client.post("/admin/edges", json={"a_id": a["id"], "b_id": b["id"], **extra}, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


def walkway_between(data, a, b):
    ends = {a["id"], b["id"]}
    return next((e for e in data["edges"] if {e["a"], e["b"]} == ends), None)


def problems_for(data, node, severities=("error", "warning")):
    return [p["message"] for p in data["problems"] if p["node_id"] == node["id"] and p["severity"] in severities]


def annex_room(client, headers, number):
    return next(r for r in client.get("/search", params={"q": number}, headers=headers).json()
                if r["building"] == "Test Annex" and r["number"] == number)


def remove_building(client, admin, building_id):
    """Delete a building and everything on it. Doesn't assert, so it's safe in clean-up code."""
    data = editor_map(client, admin)
    floors = {f["id"] for b in data["buildings"] if b["id"] == building_id for f in b["floors"]}
    for node in data["nodes"]:
        if node["floor_id"] in floors:
            client.delete(f"/admin/nodes/{node['id']}", headers=admin)
    return client.delete(f"/admin/buildings/{building_id}", headers=admin).status_code


@pytest.fixture(scope="module")
def annex(client, admin):
    r = client.post(f"/admin/campuses/{campus_id(client, admin)}/buildings",
                    json={"name": "Test Annex", "code": "TA"}, headers=admin)
    assert r.status_code == 201, r.text
    building = r.json()
    second = client.post(f"/admin/buildings/{building['id']}/floors", json={"level": 2}, headers=admin)
    assert second.status_code == 201, second.text
    yield {"id": building["id"], "floor1": building["floors"][0]["id"], "floor2": second.json()["id"]}
    assert remove_building(client, admin, building["id"]) == 204


# ---- Who can edit, and the sample building ------------------------------------------------

def test_only_admins_can_edit_the_map(client, student):
    cid = campus_id(client, student)
    assert client.get(f"/admin/campuses/{cid}/map", headers=student).status_code == 403
    assert client.post("/admin/nodes", json={"floor_id": 1, "kind": "hallway", "x": 0, "y": 0},
                       headers=student).status_code == 403
    assert client.delete("/admin/edges/1", headers=student).status_code == 403
    assert client.get(f"/admin/campuses/{cid}/map").status_code == 401


def test_sample_hall_passes_the_map_check(client, admin):
    data = editor_map(client, admin)
    assert [p for p in data["problems"] if p["severity"] != "info"] == []
    room_nodes = {r["node_id"] for r in data["rooms"]}
    assert all(n["tag"] for n in data["nodes"] if n["id"] in room_nodes), "every sample room has a Knights Tag"
    assert all(isinstance(e["id"], int) for e in data["edges"])


# ---- Buildings and floors -------------------------------------------------------------------

def test_buildings_and_floors(client, admin):
    cid = campus_id(client, admin)
    r = client.post(f"/admin/campuses/{cid}/buildings", json={"name": " Scratch Hall ", "code": "scr"}, headers=admin)
    assert r.status_code == 201, r.text
    building = r.json()
    try:
        assert building["name"] == "Scratch Hall" and building["code"] == "SCR"
        assert [f["name"] for f in building["floors"]] == ["Floor 1"]
        same_code = client.post(f"/admin/campuses/{cid}/buildings", json={"name": "Copy", "code": "sh"}, headers=admin)
        assert same_code.status_code == 409  # Sample Hall's code
        assert any(p["building_id"] == building["id"] and "no places yet" in p["message"]
                   for p in editor_map(client, admin)["problems"])

        floor1 = building["floors"][0]["id"]
        only_floor = client.delete(f"/admin/floors/{floor1}", headers=admin)
        assert only_floor.status_code == 409 and "at least one floor" in only_floor.json()["detail"]
        upstairs = client.post(f"/admin/buildings/{building['id']}/floors", json={"level": 2}, headers=admin)
        assert upstairs.status_code == 201 and upstairs.json()["name"] == "Floor 2"
        floor2 = upstairs.json()["id"]
        assert client.post(f"/admin/buildings/{building['id']}/floors", json={"level": 2}, headers=admin).status_code == 409
        renamed = client.patch(f"/admin/floors/{floor2}", json={"name": "Mezzanine"}, headers=admin)
        assert renamed.status_code == 200 and renamed.json()["name"] == "Mezzanine"
        assert client.patch(f"/admin/floors/{floor2}", json={"level": 1}, headers=admin).status_code == 409

        point = add(client, admin, floor1, "hallway", 0, 0)
        assert client.delete(f"/admin/floors/{floor1}", headers=admin).status_code == 409  # a place is on it
        assert client.delete(f"/admin/buildings/{building['id']}", headers=admin).status_code == 409
        assert client.delete(f"/admin/nodes/{point['id']}", headers=admin).status_code == 204
        assert client.delete(f"/admin/floors/{floor2}", headers=admin).status_code == 204
        assert client.delete(f"/admin/buildings/{building['id']}", headers=admin).status_code == 204
    finally:
        remove_building(client, admin, building["id"])
    assert all(b["id"] != building["id"] for b in editor_map(client, admin)["buildings"])


# ---- Drawing a floor ---------------------------------------------------------------------------

def test_draw_a_floor_and_route_through_it(client, admin, student, annex):
    f1 = annex["floor1"]
    door = add(client, admin, f1, "entrance", 0, 0, label="Front door")
    hall_10 = add(client, admin, f1, "hallway", 10, 0, connect_to=[door["id"]])
    hall_20 = add(client, admin, f1, "hallway", 20, 0, connect_to=[hall_10["id"]])
    room = add(client, admin, f1, "room", 20, 8, room={"number": "110", "kind": "lab"},
               connect_to=[hall_20["id"]], tag=True)
    assert door["label"] == "Front door" and hall_10["label"] == "Floor 1 hallway"
    assert room["label"] == "Room 110" and room["tag"] == "KT-TA-1-R110"

    found = annex_room(client, student, "110")
    assert found["name"] == "Lab 110" and found["floor_level"] == 1
    r = client.post("/routes", json={"from_node_id": door["id"], "to_room_id": found["id"], "alternates": 0},
                    headers=student)
    assert r.status_code == 200, r.text
    route = r.json()["routes"][0]
    assert route["distance_m"] == 28.0  # 10 + 10 along the hallway, then 8 to the door
    assert route["steps"][-1]["instruction"] == "You have arrived at Room 110"

    # The new tag waits on the dashboard for its first report, and its sign already works.
    tags = {t["hardware_id"]: t for t in client.get("/admin/tags", headers=admin).json()}
    assert tags["KT-TA-1-R110"]["status"] == "never_seen"
    with SessionLocal() as db:
        secret = db.query(Tag).filter(Tag.hardware_id == "KT-TA-1-R110").one().secret
    code = tag_crypto.ephemeral_id(secret, tag_crypto.current_window())
    assert client.post("/locate/sign", json={"code": code}, headers=student).json()["node_id"] == room["id"]

    data = editor_map(client, admin)
    assert problems_for(data, room) == [] and problems_for(data, door) == []
    duplicate = client.post("/admin/nodes", json={"floor_id": f1, "kind": "room", "x": 30, "y": 8,
                                                  "room": {"number": "110"}}, headers=admin)
    assert duplicate.status_code == 409 and "already has a room 110" in duplicate.json()["detail"]


def test_moving_a_place_stretches_its_walkways(client, admin, annex):
    a = add(client, admin, annex["floor1"], "hallway", 0, 20)
    b = add(client, admin, annex["floor1"], "hallway", 6, 20, connect_to=[a["id"]])
    assert walkway_between(editor_map(client, admin), a, b)["distance_m"] == 6.0
    moved = client.patch(f"/admin/nodes/{b['id']}", json={"x": 3, "y": 24}, headers=admin)
    assert moved.status_code == 200 and (moved.json()["x"], moved.json()["y"]) == (3.0, 24.0)
    assert walkway_between(editor_map(client, admin), a, b)["distance_m"] == 5.0


def test_splitting_a_walkway(client, admin, annex):
    a = add(client, admin, annex["floor1"], "hallway", 40, 20)
    b = add(client, admin, annex["floor1"], "hallway", 60, 20, connect_to=[a["id"]])
    edge = walkway_between(editor_map(client, admin), a, b)
    r = client.post(f"/admin/edges/{edge['id']}/split", json={"x": 47, "y": 23}, headers=admin)
    assert r.status_code == 201, r.text
    middle = r.json()
    assert (middle["x"], middle["y"], middle["kind"]) == (47.0, 20.0, "hallway")  # on the walkway, not where clicked
    data = editor_map(client, admin)
    assert walkway_between(data, a, b) is None
    assert walkway_between(data, a, middle)["distance_m"] == 7.0
    assert walkway_between(data, middle, b)["distance_m"] == 13.0
    at_the_end = client.post(f"/admin/edges/{walkway_between(data, a, middle)['id']}/split",
                             json={"x": 40.1, "y": 20}, headers=admin)
    assert at_the_end.status_code == 422


def test_linking_floors_and_the_accessibility_check(client, admin, student, annex):
    f1, f2 = annex["floor1"], annex["floor2"]
    door = add(client, admin, f1, "entrance", 100, 0)
    stairs_1 = add(client, admin, f1, "stairs", 110, 0, connect_to=[door["id"]])
    stairs_2 = add(client, admin, f2, "stairs", 110, 0)
    room = add(client, admin, f2, "room", 110, 8, room={"number": "210"}, connect_to=[stairs_2["id"]])
    assert any("can't be reached" in m for m in problems_for(editor_map(client, admin), room))

    hallway_to_stairs = client.post("/admin/edges", json={"a_id": door["id"], "b_id": stairs_2["id"]}, headers=admin)
    assert hallway_to_stairs.status_code == 422
    stairs = join(client, admin, stairs_1, stairs_2)
    assert (stairs["kind"], stairs["accessible"], stairs["distance_m"]) == ("stairs", False, 15.0)
    assert client.patch(f"/admin/edges/{stairs['id']}", json={"accessible": True}, headers=admin).status_code == 422

    # Reachable now, but only by stairs, so there's no accessible route.
    assert any("only be reached using stairs" in m for m in problems_for(editor_map(client, admin), room))
    target = annex_room(client, student, "210")["id"]
    body = {"from_node_id": door["id"], "to_room_id": target, "accessible_only": True}
    assert client.post("/routes", json=body, headers=student).status_code == 404

    lift_1 = add(client, admin, f1, "elevator", 120, 0, connect_to=[door["id"]])
    lift_2 = add(client, admin, f2, "elevator", 120, 0, connect_to=[room["id"]])
    lift = join(client, admin, lift_1, lift_2)
    assert (lift["kind"], lift["accessible"], lift["distance_m"]) == ("elevator", True, 25.0)
    assert problems_for(editor_map(client, admin), room) == []
    steps = client.post("/routes", json=body, headers=student).json()["routes"][0]["steps"]
    assert any(s["maneuver"] == "elevator" for s in steps)

    # A walkway with steps on the way to the elevator blocks the accessible route again.
    to_lift = walkway_between(editor_map(client, admin), door, lift_1)
    assert client.patch(f"/admin/edges/{to_lift['id']}", json={"accessible": False}, headers=admin).json()["accessible"] is False
    assert client.post("/routes", json=body, headers=student).status_code == 404
    client.patch(f"/admin/edges/{to_lift['id']}", json={"accessible": True}, headers=admin)
    assert client.post("/routes", json=body, headers=student).status_code == 200

    # Renumbering a floor changes how far the stairs climb.
    client.patch(f"/admin/floors/{f2}", json={"level": 3}, headers=admin)
    assert walkway_between(editor_map(client, admin), stairs_1, stairs_2)["distance_m"] == 30.0
    client.patch(f"/admin/floors/{f2}", json={"level": 2}, headers=admin)
    assert walkway_between(editor_map(client, admin), stairs_1, stairs_2)["distance_m"] == 15.0


# ---- Changing and deleting ------------------------------------------------------------------------

def test_renaming_a_room(client, admin, student, annex):
    room = add(client, admin, annex["floor1"], "room", 50, -28, room={"number": "112"})
    add(client, admin, annex["floor1"], "room", 60, -28, room={"number": "113"})
    r = client.patch(f"/admin/nodes/{room['id']}", json={"room": {"number": "112A", "name": "Study Room", "kind": "other"}},
                     headers=admin)
    assert r.status_code == 200 and r.json()["label"] == "Room 112A"
    found = annex_room(client, student, "112A")
    assert (found["name"], found["kind"]) == ("Study Room", "other")
    client.patch(f"/admin/nodes/{room['id']}", json={"room": {"name": ""}}, headers=admin)
    assert annex_room(client, student, "112A")["name"] == "Room 112A"  # blank goes back to the standard name

    assert client.patch(f"/admin/nodes/{room['id']}", json={"room": {"number": "113"}}, headers=admin).status_code == 409
    assert client.patch(f"/admin/nodes/{room['id']}", json={"label": "Lounge"}, headers=admin).status_code == 422


def test_adding_and_removing_a_tag(client, admin, annex):
    point = add(client, admin, annex["floor1"], "hallway", 30, -20)
    r = client.post(f"/admin/nodes/{point['id']}/tag", json={"hardware_id": "KT-TA-CUSTOM"}, headers=admin)
    assert r.status_code == 201 and r.json()["tag"] == "KT-TA-CUSTOM"
    assert client.post(f"/admin/nodes/{point['id']}/tag", json={}, headers=admin).status_code == 409  # has one
    other = add(client, admin, annex["floor1"], "hallway", 40, -20)
    taken = client.post(f"/admin/nodes/{other['id']}/tag", json={"hardware_id": "kt-ta-custom"}, headers=admin)
    assert taken.status_code == 409
    assert client.delete(f"/admin/nodes/{point['id']}/tag", headers=admin).status_code == 204
    assert client.delete(f"/admin/nodes/{point['id']}/tag", headers=admin).status_code == 404


def test_deleting_a_place_removes_its_walkways_and_tag(client, admin, student, annex):
    hall = add(client, admin, annex["floor1"], "hallway", 0, -20)
    room = add(client, admin, annex["floor1"], "room", 0, -28, room={"number": "111"}, connect_to=[hall["id"]], tag=True)
    assert room["tag"] == "KT-TA-1-R111"
    assert client.delete(f"/admin/nodes/{room['id']}", headers=admin).status_code == 204
    data = editor_map(client, admin)
    assert room["id"] not in {n["id"] for n in data["nodes"]}
    assert not any(room["id"] in (e["a"], e["b"]) for e in data["edges"])
    assert "KT-TA-1-R111" not in {t["hardware_id"] for t in client.get("/admin/tags", headers=admin).json()}
    assert not any(r["building"] == "Test Annex" for r in client.get("/search", params={"q": "111"}, headers=student).json())


def test_a_room_in_a_class_schedule_cant_be_deleted(client, admin):
    room = next(r for r in editor_map(client, admin)["rooms"] if r["number"] == "104" and r["building"] == "Sample Hall")
    r = client.delete(f"/admin/nodes/{room['node_id']}", headers=admin)
    assert r.status_code == 409 and "class schedule" in r.json()["detail"]


def test_bad_map_edits_are_refused(client, admin, annex):
    f1, f2 = annex["floor1"], annex["floor2"]

    def post(path, body):
        return client.post(path, json=body, headers=admin).status_code

    assert post("/admin/nodes", {"floor_id": f1, "kind": "pool", "x": 0, "y": 0}) == 422
    assert post("/admin/nodes", {"floor_id": f1, "kind": "room", "x": 0, "y": 0}) == 422  # no room number
    assert post("/admin/nodes", {"floor_id": f1, "kind": "hallway", "x": 0, "y": 0, "room": {"number": "1"}}) == 422
    assert post("/admin/nodes", {"floor_id": f1, "kind": "hallway", "x": 99_999, "y": 0}) == 422
    assert post("/admin/nodes", {"floor_id": 999_999, "kind": "hallway", "x": 0, "y": 0}) == 404

    upstairs = add(client, admin, f2, "hallway", 0, 50)
    assert post("/admin/nodes", {"floor_id": f1, "kind": "hallway", "x": 0, "y": 50, "connect_to": [upstairs["id"]]}) == 422
    here = add(client, admin, f1, "hallway", 0, 50)
    there = add(client, admin, f1, "hallway", 10, 50, connect_to=[here["id"]])
    assert post("/admin/edges", {"a_id": here["id"], "b_id": here["id"]}) == 422
    assert post("/admin/edges", {"a_id": there["id"], "b_id": here["id"]}) == 409  # already joined
    sample_room = next(r for r in editor_map(client, admin)["rooms"] if r["building"] == "Sample Hall")
    assert post("/admin/edges", {"a_id": here["id"], "b_id": sample_room["node_id"]}) == 422  # another building
