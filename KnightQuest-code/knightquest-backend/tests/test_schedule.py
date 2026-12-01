"""The class schedule (slide 26's calendar). Each user's classes are private to them."""


def room_id(client, headers, number):
    rooms = client.get("/search", params={"q": number}, headers=headers).json()
    return next(r for r in rooms if r["number"] == number)["id"]


def valid_class(client, headers, **changes):
    return {"course": "HIST 2111", "title": "US History I", "room_id": room_id(client, headers, "203"),
            "days": [2, 4], "start_time": "08:00", "end_time": "09:15", **changes}


def test_students_start_with_sample_classes(client, student):
    courses = {c["course"] for c in client.get("/me/schedule", headers=student).json()}
    assert {"ENGL 1101", "CHEM 1211", "ITEC 1001", "MATH 1111"} <= courses


def test_add_edit_and_delete_a_class(client, student):
    r = client.post("/me/schedule", json=valid_class(client, student, course="  HIST 2111 ", days=[4, 2, 2]),
                    headers=student)
    assert r.status_code == 201, r.text
    added = r.json()
    assert added["course"] == "HIST 2111" and added["days"] == [2, 4] and added["room"]["number"] == "203"

    moved = valid_class(client, student, room_id=room_id(client, student, "106"))
    edited = client.put(f"/me/schedule/{added['id']}", json=moved, headers=student)
    assert edited.status_code == 200 and edited.json()["room"]["number"] == "106"

    assert client.delete(f"/me/schedule/{added['id']}", headers=student).status_code == 204
    assert all(c["id"] != added["id"] for c in client.get("/me/schedule", headers=student).json())


def test_each_part_of_a_class_is_checked(client, student):
    def post(**changes):
        return client.post("/me/schedule", json=valid_class(client, student, **changes), headers=student)

    backwards = post(start_time="10:00", end_time="09:00")
    assert backwards.status_code == 422 and "end after it starts" in backwards.text
    assert post(days=[0]).status_code == 422
    assert post(days=[]).status_code == 422
    assert post(start_time="25:00").status_code == 422
    assert post(course="   ").status_code == 422
    no_room = post(room_id=999_999)
    assert no_room.status_code == 422 and "doesn't exist" in no_room.text


def test_schedules_are_private(client, student, admin):
    theirs = client.get("/me/schedule", headers=student).json()[0]
    assert client.get("/me/schedule", headers=admin).json() == []
    assert client.put(f"/me/schedule/{theirs['id']}", json=valid_class(client, admin), headers=admin).status_code == 404
    assert client.delete(f"/me/schedule/{theirs['id']}", headers=admin).status_code == 404
    assert client.get("/me/schedule").status_code == 401
