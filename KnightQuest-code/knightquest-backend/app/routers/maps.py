"""Diagram steps 2.0 (correct server/institution), 3.0 (load map) and 5.0 (find room)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..auth import current_user
from ..database import get_db
from ..models import Building, Campus, Edge, Institution, Node, Room
from ..schemas import RoomOut

router = APIRouter(tags=["2.0-5.0 Campus map & search"], dependencies=[Depends(current_user)])


def room_out(room: Room) -> RoomOut:
    return RoomOut(
        id=room.id, number=room.number, name=room.name, kind=room.kind,
        building=room.building.name, floor_level=room.node.floor.level, node_id=room.node_id,
    )


@router.get("/institutions")
def list_institutions(db: Session = Depends(get_db)):
    return [
        {"slug": i.slug, "name": i.name, "campuses": [{"id": c.id, "name": c.name} for c in i.campuses]}
        for i in db.query(Institution)
    ]


def building_out(building: Building) -> dict:
    return {"id": building.id, "code": building.code, "name": building.name,
            "floors": [{"id": f.id, "level": f.level, "name": f.name} for f in building.floors]}


def load_campus(db: Session, campus: Campus) -> tuple[list[Node], list[Edge], list[Room]]:
    """Every place, walkway and room on a campus."""
    floor_ids = [f.id for b in campus.buildings for f in b.floors]
    nodes = db.query(Node).filter(Node.floor_id.in_(floor_ids)).all()
    node_ids = {n.id for n in nodes}
    edges = [e for e in db.query(Edge).filter(Edge.a_id.in_(node_ids)) if e.b_id in node_ids]
    rooms = db.query(Room).join(Building).filter(Building.campus_id == campus.id).all()
    return nodes, edges, rooms


def campus_map_data(campus: Campus, nodes: list[Node], edges: list[Edge], rooms: list[Room],
                    tags: dict[int, str] | None = None) -> dict:
    """The campus as the web app draws it. With `tags` (node id -> tag ID), each place says which tag it has."""
    def node_out(n: Node) -> dict:
        out = {"id": n.id, "floor_id": n.floor_id, "x": n.x, "y": n.y, "kind": n.kind, "label": n.label}
        if tags is not None:
            out["tag"] = tags.get(n.id)
        return out

    return {
        "campus": {"id": campus.id, "name": campus.name, "institution": campus.institution.name},
        "buildings": [building_out(b) for b in campus.buildings],
        "rooms": [room_out(r) for r in rooms],
        "nodes": [node_out(n) for n in nodes],
        "edges": [{"id": e.id, "a": e.a_id, "b": e.b_id, "distance_m": round(e.distance, 1), "kind": e.kind,
                   "accessible": e.accessible} for e in edges],
    }


@router.get("/campuses/{campus_id}/map")
def campus_map(campus_id: int, db: Session = Depends(get_db)):
    """Everything the app needs to draw the campus: buildings, floors, rooms, and the walk graph."""
    campus = db.get(Campus, campus_id)
    if campus is None:
        raise HTTPException(404, "Campus not found")
    return campus_map_data(campus, *load_campus(db, campus))


@router.get("/search", response_model=list[RoomOut])
def search_rooms(
    q: str = Query(min_length=1, max_length=50, description="Room number or name, e.g. 212 or 'lab'"),
    building: str | None = Query(None, max_length=20, description="Optional building code"),
    db: Session = Depends(get_db),
):
    pattern = f"%{q.strip()}%"
    query = db.query(Room).join(Building).filter(or_(Room.number.ilike(pattern), Room.name.ilike(pattern)))
    if building:
        query = query.filter(Building.code.ilike(building))
    rooms = query.limit(25).all()
    # Exact room-number matches first.
    rooms.sort(key=lambda r: (r.number.lower() != q.strip().lower(), r.number))
    return [room_out(r) for r in rooms]
