"""Dev-only helpers, mounted only when KQ_DEV_MODE=1.

Turn dev mode OFF for anything real: these endpoints reveal what the tags are
broadcasting, which is exactly what the rotating tag IDs are meant to protect.
"""
import math

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .. import tag_crypto
from ..auth import current_user, require_admin
from ..config import ACCESS_POINT_KEYS, BASE_DIR, TAG_WINDOW_SECONDS
from ..database import get_db
from ..models import Floor, Node, Room, Tag
from ..schemas import SimulateScanRequest, SimulateScanResponse, TagProvision

router = APIRouter(prefix="/dev", tags=["Dev only"])

PI_SIGN_PROGRAM = BASE_DIR / "pi" / "knightquest_sign.py"

# A simple radio model for a BLE beacon: about -59 dBm at 1 m, losing 20 dB
# every time the distance grows tenfold, plus ~15 dB per floor in between.
TX_POWER_AT_1M = -59
PATH_LOSS_EXPONENT = 2.0
FLOOR_LOSS_DB = 15
HEARING_LIMIT_DBM = -95
MAX_READINGS = 20


@router.get("/tags/{hardware_id}/broadcast", dependencies=[Depends(require_admin)])
def tag_broadcast(hardware_id: str, db: Session = Depends(get_db)):
    """What this tag is broadcasting right now, so you can test /locate without hardware."""
    tag = db.query(Tag).filter(Tag.hardware_id == hardware_id).first()
    if tag is None:
        raise HTTPException(404, "Tag not found")
    return {"hardware_id": tag.hardware_id, "location": tag.node.label,
            "broadcast_id": tag_crypto.ephemeral_id(tag.secret, tag_crypto.current_window())}


@router.post("/simulate-scan", response_model=SimulateScanResponse, dependencies=[Depends(current_user)])
def simulate_scan(body: SimulateScanRequest, db: Session = Depends(get_db)):
    """Pretend to be a phone standing at (x, y) on a floor: which tag broadcasts would it hear, and how loud?

    Browsers can't scan for Bluetooth beacons, so the web app's "Locate me" demo calls this
    and then sends the readings to /locate exactly the way the phone app would.
    """
    floor = db.get(Floor, body.floor_id)
    if floor is None:
        raise HTTPException(404, "Floor not found")
    window = tag_crypto.current_window()
    tags = db.query(Tag).join(Tag.node).join(Node.floor).filter(Floor.building_id == floor.building_id)
    readings = []
    for tag in tags:
        distance = max(1.0, math.hypot(tag.node.x - body.x, tag.node.y - body.y))
        floors_apart = abs(tag.node.floor.level - floor.level)
        rssi = TX_POWER_AT_1M - 10 * PATH_LOSS_EXPONENT * math.log10(distance) - FLOOR_LOSS_DB * floors_apart
        if rssi >= HEARING_LIMIT_DBM:
            readings.append({"broadcast_id": tag_crypto.ephemeral_id(tag.secret, window), "rssi": round(rssi)})
    readings.sort(key=lambda r: r["rssi"], reverse=True)
    return {"readings": readings[:MAX_READINGS]}


@router.get("/tags/{hardware_id}/provision", response_model=TagProvision)
def provision_tag(hardware_id: str, x_ap_key: str = Header(..., description="Access point key"),
                  db: Session = Depends(get_db)):
    """Give a tag (for the demo, the Raspberry Pi sign) its secret and what to show.

    Stand-in for programming each tag with its secret when it's installed. It hands
    out a secret, so it needs the access point key and only exists in dev mode.
    """
    if x_ap_key not in ACCESS_POINT_KEYS:
        raise HTTPException(401, "Unknown access point key")
    tag = db.query(Tag).filter(Tag.hardware_id == hardware_id).first()
    if tag is None:
        raise HTTPException(404, "Tag not found")
    room = db.query(Room).filter(Room.node_id == tag.node_id).first()
    return TagProvision(
        hardware_id=tag.hardware_id,
        secret=tag.secret,
        window_seconds=TAG_WINDOW_SECONDS,
        label=room.number if room else tag.node.label,
        name=room.name if room else tag.node.label,
        building=tag.node.floor.building.name,
        floor_name=tag.node.floor.name,
    )


@router.get("/pi/knightquest_sign.py", include_in_schema=False)
def pi_sign_program():
    """Lets the Pi download its program with one curl command. No secrets inside."""
    return FileResponse(PI_SIGN_PROGRAM, media_type="text/x-python")
