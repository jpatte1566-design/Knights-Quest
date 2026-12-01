"""Fills an empty database with a made-up sample building for demos.

Sample Hall (2 floors)
  Each floor has one long east-west hallway (x = 0..100 m, y = 0) with an
  intersection node every 10 m. Rooms sit 8 m off the hallway: odd numbers on
  the north side (y = +8), even numbers on the south side (y = -8).
  Stairs at the west end, elevator at the east end, main entrance on floor 1.

      Stairs  101       103       105       107    Restroom
        |      |         |         |         |        |
      H0--H1--H2--H3--H4--H5--H6--H7--H8--H9--H10--Elevator
               |         |    |    |         |        |
              102       104 Entr. 106       108   Office/Lab

Run directly to rebuild the database:  python -m app.seed --reset
"""
import secrets
import sys

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from .database import Base, SessionLocal, engine
from .models import Building, Campus, Edge, Floor, Institution, Node, Room, ScheduleEntry, Tag, User
from .routing import FLOOR_CHANGE_M

ROOM_X = [20, 40, 60, 80]

# Sample classes for student1, so the schedule and "next class" have something to show.
SAMPLE_SCHEDULE = [
    # course, title, room, days (Monday = 1), start, end
    ("ENGL 1101", "English Composition I", "104", "135", "09:00", "09:50"),
    ("CHEM 1211", "Principles of Chemistry I", "205", "24", "11:00", "12:15"),
    ("ITEC 1001", "Introduction to Computing", "209", "13", "13:00", "14:15"),
    ("MATH 1111", "College Algebra", "108", "24", "14:30", "15:45"),
]


def seed_schedule(db: Session) -> None:
    student = db.query(User).filter(User.username == "student1").first()
    if student is None:
        return
    rooms = {room.number: room for room in db.query(Room)}
    for course, title, number, days, start, end in SAMPLE_SCHEDULE:
        if number in rooms:
            db.add(ScheduleEntry(user_id=student.id, room_id=rooms[number].id, course=course, title=title,
                                 days=days, start_time=start, end_time=end))
    db.commit()


def seed(db: Session) -> bool:
    """Fill an empty database. Returns False if it already had data."""
    if db.query(Institution).first():
        return False

    mga = Institution(slug="mga", name="Middle Georgia State University")
    macon = Campus(name="Macon Campus", institution=mga)
    hall = Building(code="SH", name="Sample Hall", campus=macon)
    db.add_all([mga, macon, hall])
    db.flush()

    floor_nodes: dict[int, dict[str, Node]] = {}

    def node(floor: Floor, x, y, kind, label) -> Node:
        n = Node(floor_id=floor.id, x=x, y=y, kind=kind, label=label)
        db.add(n)
        return n

    def edge(a: Node, b: Node, distance=None, kind="walk", accessible=True):
        if distance is None:
            distance = ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5
        db.add(Edge(a_id=a.id, b_id=b.id, distance=distance, kind=kind, accessible=accessible))

    def room(floor_nodes_, floor, number, name, x, y, kind="classroom"):
        n = node(floor, x, y, "room", f"Room {number}")
        db.flush()
        edge(floor_nodes_[f"H{x // 10}"], n)
        db.add(Room(building_id=hall.id, node_id=n.id, number=number, name=name, kind=kind))
        return n

    for level in (1, 2):
        floor = Floor(building_id=hall.id, level=level, name=f"Floor {level}")
        db.add(floor)
        db.flush()
        nodes: dict[str, Node] = {}
        for i in range(11):
            nodes[f"H{i}"] = node(floor, i * 10, 0, "hallway", f"Floor {level} hallway {i * 10} m")
        nodes["stairs"] = node(floor, 0, 5, "stairs", "West stairs")
        nodes["elevator"] = node(floor, 100, 5, "elevator", "East elevator")
        db.flush()
        for i in range(10):
            edge(nodes[f"H{i}"], nodes[f"H{i + 1}"])
        edge(nodes["H0"], nodes["stairs"])
        edge(nodes["H10"], nodes["elevator"])

        base = level * 100
        for i, x in enumerate(ROOM_X):
            nodes[f"r{base + 2 * i + 1}"] = room(nodes, floor, str(base + 2 * i + 1), f"Classroom {base + 2 * i + 1}", x, 8)
            nodes[f"r{base + 2 * i + 2}"] = room(nodes, floor, str(base + 2 * i + 2), f"Classroom {base + 2 * i + 2}", x, -8)
        nodes["restroom"] = room(nodes, floor, f"{level}R", f"Floor {level} Restrooms", 90, 8, "restroom")
        if level == 1:
            nodes["r109"] = room(nodes, floor, "109", "Front Office", 90, -8, "office")
            nodes["entrance"] = node(floor, 50, -15, "entrance", "Main entrance")
            db.flush()
            edge(nodes["H5"], nodes["entrance"])
        else:
            nodes["r209"] = room(nodes, floor, "209", "Computer Lab", 90, -8, "lab")
        floor_nodes[level] = nodes

    db.flush()
    f1, f2 = floor_nodes[1], floor_nodes[2]
    edge(f1["stairs"], f2["stairs"], FLOOR_CHANGE_M["stairs"], kind="stairs", accessible=False)
    edge(f1["elevator"], f2["elevator"], FLOOR_CHANGE_M["elevator"], kind="elevator")

    # One tag behind every room sign, plus stairs, elevators and the entrance.
    for level, nodes in floor_nodes.items():
        for key, n in nodes.items():
            if n.kind in ("room", "stairs", "elevator", "entrance"):
                hw = f"KT-SH-{level}-{key.upper()}"
                db.add(Tag(hardware_id=hw, node_id=n.id, secret=secrets.token_hex(16), battery_percent=100))

    db.add_all([
        User(username="student1", display_name="Demo Student", role="student"),
        User(username="faculty1", display_name="Demo Faculty", role="faculty"),
        User(username="admin1", display_name="Demo Admin", role="admin"),
    ])
    db.commit()
    seed_schedule(db)
    return True


def init_db(reset: bool = False) -> None:
    from . import models  # noqa: F401  (registers tables)
    if reset:
        Base.metadata.drop_all(engine)
    had_schedules = inspect(engine).has_table("schedule_entries")
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if not seed(db) and not had_schedules:
            seed_schedule(db)  # a database from before schedules existed gets the sample classes once


if __name__ == "__main__":
    init_db(reset="--reset" in sys.argv)
    print("Database ready.")
