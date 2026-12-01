"""Works out where the user is: from the tags their phone can hear, or from a
room sign they scanned.

Tags heard over Bluetooth: the phone sends a list of (broadcast ID, signal
strength). We keep only genuine, current tags, pick the floor of the strongest
one, and estimate a position from the strongest few tags on that floor,
weighting stronger signals more. The answer is snapped to the nearest node on
that floor so it can be used as the start of a route.

Sign scanned: the QR code on a room sign holds that tag's current rotating ID,
so a valid code means the user is standing at the sign.

Privacy: nothing here is saved. What the phone sends is used once and thrown away.
"""
import math

from sqlalchemy.orm import Session

from . import tag_crypto
from .config import TAG_WINDOW_SECONDS
from .models import Node

TOP_N = 3
# A sign code older than this is treated as unknown; a younger one gets an "expired" message.
SIGN_LOOKBACK_SECONDS = 3600


class LocateError(Exception):
    """What the phone sent can't be used. The message is meant for the user."""


def _weight(rssi: int) -> float:
    # RSSI is in dBm, e.g. -50 (very close) to -95 (far). Convert to a positive
    # weight that roughly tracks received power, so -55 counts far more than -80.
    return 10 ** ((rssi + 100) / 20)


def _result(node: Node, *, x: float, y: float, confidence: str, used: int, rejected: int) -> dict:
    return {
        "node_id": node.id,
        "label": node.label,
        "floor_id": node.floor_id,
        "floor_level": node.floor.level,
        "building": node.floor.building.name,
        "x": round(x, 1),
        "y": round(y, 1),
        "confidence": confidence,
        "tags_used": used,
        "tags_rejected": rejected,
    }


def locate(db: Session, readings: list[tuple[str, int]]) -> dict | None:
    heard = []
    rejected = 0
    for broadcast_id, rssi in readings:
        tag = tag_crypto.resolve(db, broadcast_id)
        if tag is None:
            rejected += 1
        else:
            heard.append((tag, rssi))
    if not heard:
        return None

    heard.sort(key=lambda t: t[1], reverse=True)
    floor_id = heard[0][0].node.floor_id
    same_floor = [(t, r) for t, r in heard if t.node.floor_id == floor_id][:TOP_N]

    total = sum(_weight(r) for _, r in same_floor)
    x = sum(t.node.x * _weight(r) for t, r in same_floor) / total
    y = sum(t.node.y * _weight(r) for t, r in same_floor) / total

    nearest = min(
        db.query(Node).filter(Node.floor_id == floor_id),
        key=lambda n: math.hypot(n.x - x, n.y - y),
    )
    strongest = heard[0][1]
    # Roughly: high = within ~3 m of a tag, medium = within ~18 m, low = further.
    confidence = "high" if strongest >= -70 else "medium" if strongest >= -85 else "low"
    return _result(nearest, x=x, y=y, confidence=confidence, used=len(same_floor), rejected=rejected)


def _how_long(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return f"{round(seconds)} seconds"
    if minutes < 60:
        return "1 minute" if minutes == 1 else f"{minutes} minutes"
    return "over an hour"


def locate_by_sign(db: Session, code: str) -> dict:
    """The phone scanned a room sign's QR code, so the user is standing at that sign."""
    lookback = max(1, SIGN_LOOKBACK_SECONDS // TAG_WINDOW_SECONDS)
    found = tag_crypto.match(db, code, lookback=lookback)
    if found is None:
        raise LocateError("That isn't a current KnightQuest sign code. Scan the sign again.")
    tag, age = found
    if not tag.enabled:
        raise LocateError("That sign has been switched off by an admin, so it can't be used to find you right now.")
    if age not in tag_crypto.ACCEPTED_AGES:
        raise LocateError(
            f"That sign code is about {_how_long(age * TAG_WINDOW_SECONDS)} old. Sign codes change every "
            f"{TAG_WINDOW_SECONDS} seconds, so a photo or copy of a sign stops working. Scan the sign itself."
        )
    node = tag.node
    return _result(node, x=node.x, y=node.y, confidence="high", used=1, rejected=0)
