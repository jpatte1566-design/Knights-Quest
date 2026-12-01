"""Admin map editor: build and change the campus map that routes are planned on.

Slide 4 has each building mapped on site. This is where that map goes in: the
buildings and floors, the places on each floor (rooms, hallway points, stairs,
elevators, entrances), and the walkways between them (see models.py).

Walkway lengths are always worked out from the map, never typed in, so a
walkway can't be shorter than the straight line between its ends and A* stays
exact. Changes are used for the very next route anyone asks for.
"""
import math
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..database import get_db
from ..map_check import check_map
from ..models import Building, Campus, Edge, Floor, Node, Room, ScheduleEntry, Tag
from ..routing import edge_length
from ..schemas import (
    BuildingChanges, BuildingIn, FloorChanges, FloorIn, MapProblem, PlaceChanges, PlaceIn, PlaceOut,
    SplitAt, TagIn, WalkwayChanges, WalkwayIn, WalkwayOut,
)
from .maps import building_out, campus_map_data, load_campus

router = APIRouter(prefix="/admin", tags=["Admin: map editor"], dependencies=[Depends(require_admin)])

DEFAULT_LABELS = {"stairs": "Stairs", "elevator": "Elevator", "entrance": "Entrance"}
ROOM_TYPE_NAMES = {"classroom": "Classroom", "office": "Office", "lab": "Lab", "other": "Room"}
SPLIT_MIN_GAP_M = 0.5


def _get(db: Session, model, item_id: int, what: str):
    item = db.get(model, item_id)
    if item is None:
        raise HTTPException(404, f"{what} not found")
    return item


def _room_at(db: Session, node: Node) -> Room | None:
    return db.query(Room).filter(Room.node_id == node.id).first()


def _tag_at(db: Session, node: Node) -> Tag | None:
    return db.query(Tag).filter(Tag.node_id == node.id).order_by(Tag.id).first()


def _edges_at(db: Session, node: Node) -> list[Edge]:
    return db.query(Edge).filter(or_(Edge.a_id == node.id, Edge.b_id == node.id)).all()


def place_out(db: Session, node: Node) -> PlaceOut:
    tag = _tag_at(db, node)
    return PlaceOut(id=node.id, floor_id=node.floor_id, kind=node.kind, x=node.x, y=node.y, label=node.label,
                    tag=tag.hardware_id if tag else None)


def walkway_out(edge: Edge) -> WalkwayOut:
    return WalkwayOut(id=edge.id, a=edge.a_id, b=edge.b_id, kind=edge.kind, distance_m=round(edge.distance, 1),
                      accessible=edge.accessible)


def _label(kind: str, label: str, floor: Floor) -> str:
    if label:
        return label
    return f"{floor.name} hallway" if kind == "hallway" else DEFAULT_LABELS[kind]


def _room_name(kind: str, number: str, floor: Floor) -> str:
    if kind == "restroom":
        return f"{floor.name} Restrooms"
    return f"{ROOM_TYPE_NAMES[kind]} {number}"


def _check_room_number(db: Session, building: Building, number: str, room_id: int | None = None) -> None:
    query = db.query(Room).filter(Room.building_id == building.id, func.lower(Room.number) == number.lower())
    if room_id is not None:
        query = query.filter(Room.id != room_id)
    if query.first():
        raise HTTPException(409, f"{building.name} already has a room {number}")


def _check_code(db: Session, campus_id: int, code: str, building_id: int | None = None) -> None:
    query = db.query(Building).filter(Building.campus_id == campus_id, func.lower(Building.code) == code.lower())
    if building_id is not None:
        query = query.filter(Building.id != building_id)
    if query.first():
        raise HTTPException(409, f"Another building already uses the code {code.upper()}")


def _check_level(db: Session, building: Building, level: int, floor_id: int | None = None) -> None:
    query = db.query(Floor).filter(Floor.building_id == building.id, Floor.level == level)
    if floor_id is not None:
        query = query.filter(Floor.id != floor_id)
    if query.first():
        raise HTTPException(409, f"{building.name} already has a floor at level {level}")


def _place_count(db: Session, floor_ids: list[int]) -> int:
    return db.query(Node).filter(Node.floor_id.in_(floor_ids)).count() if floor_ids else 0


def _add_tag(db: Session, node: Node, hardware_id: str | None, room_number: str | None) -> Tag:
    """Put a Knights Tag at a place, with a new secret. Without an ID, make one up like KT-SH-1-R110."""
    if hardware_id:
        if db.query(Tag).filter(func.lower(Tag.hardware_id) == hardware_id.lower()).first():
            raise HTTPException(409, f"Another tag already has the ID {hardware_id}")
    else:
        what = f"R{room_number}" if room_number else node.kind
        base = re.sub(r"[^A-Za-z0-9-]+", "-", f"KT-{node.floor.building.code}-{node.floor.level}-{what}").strip("-").upper()
        hardware_id, n = base, 2
        while db.query(Tag).filter(func.lower(Tag.hardware_id) == hardware_id.lower()).first():
            hardware_id, n = f"{base}-{n}", n + 1
    tag = Tag(hardware_id=hardware_id, node_id=node.id, secret=secrets.token_hex(16), enabled=True)
    db.add(tag)
    return tag


# ---- The whole map --------------------------------------------------------------

@router.get("/campuses/{campus_id}/map")
def editor_map(campus_id: int, db: Session = Depends(get_db)):
    """The campus map plus what only admins see: each place's Knights Tag, and the map check."""
    campus = _get(db, Campus, campus_id, "Campus")
    nodes, edges, rooms = load_campus(db, campus)
    node_ids = [n.id for n in nodes]
    tags: dict[int, str] = {}
    for tag in db.query(Tag).filter(Tag.node_id.in_(node_ids)).order_by(Tag.id):
        tags.setdefault(tag.node_id, tag.hardware_id)
    data = campus_map_data(campus, nodes, edges, rooms, tags=tags)
    problems = check_map(campus.buildings, nodes, edges, rooms, set(tags))
    data["problems"] = [MapProblem(**p) for p in problems]
    return data


# ---- Buildings and floors -------------------------------------------------------

@router.post("/campuses/{campus_id}/buildings", status_code=201)
def add_building(campus_id: int, body: BuildingIn, db: Session = Depends(get_db)):
    """A new building. It starts with one floor, Floor 1."""
    campus = _get(db, Campus, campus_id, "Campus")
    _check_code(db, campus.id, body.code)
    building = Building(campus_id=campus.id, code=body.code.upper(), name=body.name)
    db.add(building)
    db.flush()
    db.add(Floor(building_id=building.id, level=1, name="Floor 1"))
    db.commit()
    db.refresh(building)
    return building_out(building)


@router.patch("/buildings/{building_id}")
def change_building(building_id: int, body: BuildingChanges, db: Session = Depends(get_db)):
    building = _get(db, Building, building_id, "Building")
    if body.code is not None:
        _check_code(db, building.campus_id, body.code, building.id)
        building.code = body.code.upper()
    if body.name is not None:
        building.name = body.name
    db.commit()
    return building_out(building)


@router.delete("/buildings/{building_id}", status_code=204)
def delete_building(building_id: int, db: Session = Depends(get_db)):
    """Only an empty building can be deleted, so nothing is lost by accident."""
    building = _get(db, Building, building_id, "Building")
    count = _place_count(db, [f.id for f in building.floors])
    if count:
        raise HTTPException(409, f"{building.name} still has {count} place{'s' if count != 1 else ''} on its floors. "
                                 "Delete them first.")
    for floor in list(building.floors):
        db.delete(floor)
    db.flush()
    db.delete(building)
    db.commit()
    return Response(status_code=204)


@router.post("/buildings/{building_id}/floors", status_code=201)
def add_floor(building_id: int, body: FloorIn, db: Session = Depends(get_db)):
    building = _get(db, Building, building_id, "Building")
    _check_level(db, building, body.level)
    floor = Floor(building_id=building.id, level=body.level, name=body.name or f"Floor {body.level}")
    db.add(floor)
    db.commit()
    return {"id": floor.id, "level": floor.level, "name": floor.name}


@router.patch("/floors/{floor_id}")
def change_floor(floor_id: int, body: FloorChanges, db: Session = Depends(get_db)):
    floor = _get(db, Floor, floor_id, "Floor")
    if body.level is not None:
        _check_level(db, floor.building, body.level, floor.id)
        floor.level = body.level
    if body.name is not None:
        floor.name = body.name
    db.flush()
    # Stairs and elevators count more for each floor they climb, so their lengths change with the level.
    floor_nodes = db.query(Node).filter(Node.floor_id == floor.id).all()
    for edge in db.query(Edge).filter(Edge.kind != "walk", or_(Edge.a_id.in_([n.id for n in floor_nodes]),
                                                               Edge.b_id.in_([n.id for n in floor_nodes]))):
        edge.distance = edge_length(edge.kind, db.get(Node, edge.a_id), db.get(Node, edge.b_id))
    db.commit()
    return {"id": floor.id, "level": floor.level, "name": floor.name}


@router.delete("/floors/{floor_id}", status_code=204)
def delete_floor(floor_id: int, db: Session = Depends(get_db)):
    floor = _get(db, Floor, floor_id, "Floor")
    count = _place_count(db, [floor.id])
    if count:
        raise HTTPException(409, f"{floor.name} still has {count} place{'s' if count != 1 else ''} on it. "
                                 "Delete them first.")
    if len(floor.building.floors) == 1:
        raise HTTPException(409, "A building needs at least one floor. Delete the building instead.")
    db.delete(floor)
    db.commit()
    return Response(status_code=204)


# ---- Places -----------------------------------------------------------------------

@router.post("/nodes", response_model=PlaceOut, status_code=201)
def add_place(body: PlaceIn, db: Session = Depends(get_db)):
    """Add a place to a floor, optionally joined to places already there and with a Knights Tag."""
    floor = _get(db, Floor, body.floor_id, "Floor")
    targets = []
    for target_id in dict.fromkeys(body.connect_to):
        target = db.get(Node, target_id)
        if target is None or target.floor_id != floor.id:
            raise HTTPException(422, "New places can only be joined to places on the same floor")
        targets.append(target)
    if body.room is not None:
        _check_room_number(db, floor.building, body.room.number)

    label = f"Room {body.room.number}" if body.room else _label(body.kind, body.label, floor)
    node = Node(floor_id=floor.id, x=round(body.x, 1), y=round(body.y, 1), kind=body.kind, label=label)
    db.add(node)
    db.flush()
    if body.room is not None:
        db.add(Room(building_id=floor.building_id, node_id=node.id, number=body.room.number, kind=body.room.kind,
                    name=body.room.name or _room_name(body.room.kind, body.room.number, floor)))
    for target in targets:
        db.add(Edge(a_id=target.id, b_id=node.id, kind="walk", accessible=True, distance=edge_length("walk", target, node)))
    if body.tag:
        _add_tag(db, node, body.tag_hardware_id, body.room.number if body.room else None)
    db.commit()
    return place_out(db, node)


@router.patch("/nodes/{node_id}", response_model=PlaceOut)
def change_place(node_id: int, body: PlaceChanges, db: Session = Depends(get_db)):
    """Move a place, rename it, or change a room's details. Its walkways stretch to follow a move."""
    node = _get(db, Node, node_id, "Place")
    room = _room_at(db, node)
    if body.room is not None:
        if room is None:
            raise HTTPException(422, "Only rooms have room details")
        changes = body.room
        if changes.number is not None and changes.number != room.number:
            _check_room_number(db, node.floor.building, changes.number, room.id)
            room.number = changes.number
            node.label = f"Room {room.number}"
        if changes.kind is not None:
            room.kind = changes.kind
        if changes.name is not None:
            room.name = changes.name or _room_name(room.kind, room.number, node.floor)
    if body.label is not None:
        if room is not None:
            raise HTTPException(422, "A room is named by its number. Change the number instead")
        node.label = _label(node.kind, body.label, node.floor)
    if body.x is not None or body.y is not None:
        node.x = round(body.x, 1) if body.x is not None else node.x
        node.y = round(body.y, 1) if body.y is not None else node.y
        for edge in _edges_at(db, node):
            edge.distance = edge_length(edge.kind, db.get(Node, edge.a_id), db.get(Node, edge.b_id))
    db.commit()
    return place_out(db, node)


@router.delete("/nodes/{node_id}", status_code=204)
def delete_place(node_id: int, db: Session = Depends(get_db)):
    """Delete a place with its walkways, its room details and its Knights Tag.

    A room that's in someone's class schedule can't be deleted, so nobody's
    class silently disappears. It can be renumbered or moved instead.
    """
    node = _get(db, Node, node_id, "Place")
    room = _room_at(db, node)
    if room is not None:
        in_use = db.query(ScheduleEntry).filter(ScheduleEntry.room_id == room.id).count()
        if in_use:
            raise HTTPException(409, f"Room {room.number} is in {in_use} class schedule{'s' if in_use != 1 else ''}, "
                                     "so it can't be deleted. Change its number or move it instead.")
        db.delete(room)
    for tag in db.query(Tag).filter(Tag.node_id == node.id):
        db.delete(tag)
    for edge in _edges_at(db, node):
        db.delete(edge)
    db.flush()
    db.delete(node)
    db.commit()
    return Response(status_code=204)


@router.post("/nodes/{node_id}/tag", response_model=PlaceOut, status_code=201)
def add_tag(node_id: int, body: TagIn, db: Session = Depends(get_db)):
    """Record a Knights Tag installed at this place. It shows on the dashboard as never seen until it reports in."""
    node = _get(db, Node, node_id, "Place")
    if _tag_at(db, node) is not None:
        raise HTTPException(409, f"{node.label} already has a Knights Tag")
    room = _room_at(db, node)
    _add_tag(db, node, body.hardware_id, room.number if room else None)
    db.commit()
    return place_out(db, node)


@router.delete("/nodes/{node_id}/tag", status_code=204)
def remove_tag(node_id: int, db: Session = Depends(get_db)):
    node = _get(db, Node, node_id, "Place")
    tags = db.query(Tag).filter(Tag.node_id == node.id).all()
    if not tags:
        raise HTTPException(404, f"{node.label} has no Knights Tag")
    for tag in tags:
        db.delete(tag)
    db.commit()
    return Response(status_code=204)


# ---- Walkways ---------------------------------------------------------------------

@router.post("/edges", response_model=WalkwayOut, status_code=201)
def add_walkway(body: WalkwayIn, db: Session = Depends(get_db)):
    """Join two places. Between floors, stairs join stairs and elevators join elevators."""
    a = _get(db, Node, body.a_id, "Place")
    b = _get(db, Node, body.b_id, "Place")
    exists = db.query(Edge).filter(or_((Edge.a_id == a.id) & (Edge.b_id == b.id),
                                       (Edge.a_id == b.id) & (Edge.b_id == a.id))).first()
    if exists:
        raise HTTPException(409, f"{a.label} and {b.label} are already joined")
    if a.floor_id == b.floor_id:
        kind, accessible = "walk", body.accessible
    elif a.floor.building_id != b.floor.building_id:
        raise HTTPException(422, "Those places are in different buildings")
    elif a.kind == b.kind == "stairs":
        kind, accessible = "stairs", False
    elif a.kind == b.kind == "elevator":
        kind, accessible = "elevator", True
    else:
        raise HTTPException(422, "Places on different floors can only be linked stairs to stairs, "
                                 "or elevator to elevator")
    edge = Edge(a_id=a.id, b_id=b.id, kind=kind, accessible=accessible, distance=edge_length(kind, a, b))
    db.add(edge)
    db.commit()
    return walkway_out(edge)


@router.patch("/edges/{edge_id}", response_model=WalkwayOut)
def change_walkway(edge_id: int, body: WalkwayChanges, db: Session = Depends(get_db)):
    """Mark a walkway as having steps (accessible routes then avoid it), or as step-free."""
    edge = _get(db, Edge, edge_id, "Walkway")
    if edge.kind != "walk":
        raise HTTPException(422, "Stairs are never step-free, and elevators always are")
    edge.accessible = body.accessible
    db.commit()
    return walkway_out(edge)


@router.delete("/edges/{edge_id}", status_code=204)
def delete_walkway(edge_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, Edge, edge_id, "Walkway"))
    db.commit()
    return Response(status_code=204)


@router.post("/edges/{edge_id}/split", response_model=PlaceOut, status_code=201)
def split_walkway(edge_id: int, body: SplitAt, db: Session = Depends(get_db)):
    """Add a hallway point partway along a walkway (the point on it nearest x, y), so something can join there."""
    edge = _get(db, Edge, edge_id, "Walkway")
    if edge.kind != "walk":
        raise HTTPException(422, "Only walkways on one floor can be split")
    a, b = db.get(Node, edge.a_id), db.get(Node, edge.b_id)
    dx, dy = b.x - a.x, b.y - a.y
    length_sq = dx * dx + dy * dy
    t = ((body.x - a.x) * dx + (body.y - a.y) * dy) / length_sq if length_sq else 0.5
    t = min(max(t, 0.0), 1.0)
    x, y = round(a.x + t * dx, 1), round(a.y + t * dy, 1)
    if min(math.hypot(x - a.x, y - a.y), math.hypot(x - b.x, y - b.y)) < SPLIT_MIN_GAP_M:
        raise HTTPException(422, "That's right at the end of the walkway. Use the place that's already there")
    node = Node(floor_id=a.floor_id, x=x, y=y, kind="hallway", label=_label("hallway", "", a.floor))
    db.add(node)
    db.flush()
    for end in (a, b):
        db.add(Edge(a_id=end.id, b_id=node.id, kind="walk", accessible=edge.accessible,
                    distance=edge_length("walk", end, node)))
    db.delete(edge)
    db.commit()
    return place_out(db, node)
