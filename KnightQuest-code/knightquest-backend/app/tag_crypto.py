"""Rotating tag IDs, so beacons and signs can't be cloned or faked.

A tag never broadcasts its permanent hardware ID. Every TAG_WINDOW_SECONDS it
broadcasts a new short ID computed as HMAC(secret, window_number). Only the tag
and the server know the secret, so only the server can tell which tag an ID
belongs to. Someone who records an ID (or photographs a sign's QR code) and
replays it later is rejected once it's a couple of windows old. This is the
defense against the "fake position data" attacks on slide 8.

Beta note: match() checks every tag, which is fine for a few hundred tags.
A real deployment would precompute a lookup table for the current window.
"""
import hashlib
import hmac
import time

from sqlalchemy.orm import Session

from .config import TAG_WINDOW_SECONDS
from .models import Tag

# How many windows old an ID may be and still count. -1 is the next window (the
# tag's clock runs a little fast), 0 the current one, 1 the previous one.
ACCEPTED_AGES = (-1, 0, 1)


def current_window(now: float | None = None) -> int:
    return int((now if now is not None else time.time()) // TAG_WINDOW_SECONDS)


def ephemeral_id(secret: str, window: int) -> str:
    digest = hmac.new(bytes.fromhex(secret), window.to_bytes(8, "big"), hashlib.sha256).digest()
    return digest[:8].hex()


def match(db: Session, broadcast_id: str, now: float | None = None, lookback: int = 1) -> tuple[Tag, int] | None:
    """Find the tag (enabled or not) that broadcast this ID, and how many windows old the ID is.

    Looks from the next window back to `lookback` windows ago, so callers can
    tell an expired ID apart from one that was never valid.
    """
    w = current_window(now)
    broadcast_id = broadcast_id.lower()
    for tag in db.query(Tag):
        for age in range(-1, max(lookback, 1) + 1):
            if hmac.compare_digest(ephemeral_id(tag.secret, w - age), broadcast_id):
                return tag, age
    return None


def resolve(db: Session, broadcast_id: str, now: float | None = None) -> Tag | None:
    """The enabled tag that broadcast this ID, or None if it's unknown, too old, or the tag is disabled."""
    found = match(db, broadcast_id, now)
    if found and found[0].enabled and found[1] in ACCEPTED_AGES:
        return found[0]
    return None
