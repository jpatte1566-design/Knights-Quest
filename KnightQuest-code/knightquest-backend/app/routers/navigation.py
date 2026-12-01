"""Diagram steps 6.0 (request location) and 7.0 (quickest route and alternates)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import locator, routing
from ..auth import current_user
from ..database import get_db
from ..models import Node, Room
from ..schemas import LocateRequest, LocateResponse, RouteRequest, RouteResponse, SignCheckIn
from .maps import room_out

router = APIRouter(tags=["6.0-7.0 Navigation"], dependencies=[Depends(current_user)])


@router.post("/locate", response_model=LocateResponse)
def locate(body: LocateRequest, db: Session = Depends(get_db)):
    """The phone sends the tag broadcasts it can hear; we return where the user is.

    Nothing about the request is stored.
    """
    result = locator.locate(db, [(r.broadcast_id, r.rssi) for r in body.readings])
    if result is None:
        raise HTTPException(422, "None of those tags are recognized. Move closer to a room sign and try again.")
    return result


@router.post("/locate/sign", response_model=LocateResponse)
def locate_by_sign(body: SignCheckIn, db: Session = Depends(get_db)):
    """The phone scanned a room sign's QR code, so you're standing at that sign.

    The code is the sign's current rotating ID, so photos and copies stop working
    after a couple of minutes. Nothing about the request is stored.
    """
    try:
        return locator.locate_by_sign(db, body.code)
    except locator.LocateError as err:
        raise HTTPException(422, str(err))


@router.post("/routes", response_model=RouteResponse)
def plan_route(body: RouteRequest, db: Session = Depends(get_db)):
    destination = db.get(Room, body.to_room_id)
    if destination is None:
        raise HTTPException(404, "Destination room not found")
    if body.from_room_id is not None:
        start_room = db.get(Room, body.from_room_id)
        if start_room is None:
            raise HTTPException(404, "Starting room not found")
        start = start_room.node_id
    else:
        if db.get(Node, body.from_node_id) is None:
            raise HTTPException(404, "Starting point not found")
        start = body.from_node_id

    graph = routing.load_graph(db, accessible_only=body.accessible_only)
    paths = routing.find_routes(graph, start, destination.node_id, alternates=body.alternates)
    if not paths:
        msg = "No accessible route found" if body.accessible_only else "No route found"
        raise HTTPException(404, msg)
    return RouteResponse(
        destination=room_out(destination),
        accessible_only=body.accessible_only,
        routes=[routing.describe(graph, p) for p in paths],
    )
