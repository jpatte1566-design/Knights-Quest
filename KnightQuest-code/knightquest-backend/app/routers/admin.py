"""Feedback (slide 24), tag monitoring dashboard data (slide 42), and access-point telemetry."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..auth import current_user, require_admin
from ..config import ACCESS_POINT_KEYS, TAG_LOW_BATTERY_PERCENT, TAG_OFFLINE_AFTER_SECONDS
from ..database import get_db
from ..models import Feedback, Tag, User
from ..schemas import FeedbackIn, FeedbackOut, TagStatus, TelemetryIn

router = APIRouter()


# ---- Feedback ---------------------------------------------------------------

@router.post("/feedback", response_model=FeedbackOut, status_code=201, tags=["Feedback"])
def send_feedback(body: FeedbackIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    fb = Feedback(user_id=user.id, category=body.category, message=body.message)
    db.add(fb)
    db.commit()
    return fb


@router.get("/admin/feedback", response_model=list[FeedbackOut], tags=["Admin"], dependencies=[Depends(require_admin)])
def list_feedback(status: str = "open", db: Session = Depends(get_db)):
    return db.query(Feedback).filter(Feedback.status == status).order_by(Feedback.created_at.desc()).all()


@router.post("/admin/feedback/{feedback_id}/resolve", response_model=FeedbackOut, tags=["Admin"],
             dependencies=[Depends(require_admin)])
def resolve_feedback(feedback_id: int, db: Session = Depends(get_db)):
    fb = db.get(Feedback, feedback_id)
    if fb is None:
        raise HTTPException(404, "Not found")
    fb.status = "resolved"
    db.commit()
    return fb


# ---- Tag monitoring ---------------------------------------------------------

def _tag_status(tag: Tag) -> TagStatus:
    if not tag.enabled:
        status = "disabled"
    elif tag.last_seen is None:
        status = "never_seen"
    elif datetime.now(timezone.utc) - tag.last_seen > timedelta(seconds=TAG_OFFLINE_AFTER_SECONDS):
        status = "offline"
    else:
        status = "online"
    return TagStatus(
        hardware_id=tag.hardware_id, location=tag.node.label, floor_level=tag.node.floor.level,
        status=status, battery_percent=tag.battery_percent,
        low_battery=tag.battery_percent is not None and tag.battery_percent < TAG_LOW_BATTERY_PERCENT,
        last_seen=tag.last_seen, last_rssi=tag.last_rssi, last_access_point=tag.last_access_point,
    )


@router.get("/admin/tags", response_model=list[TagStatus], tags=["Admin"], dependencies=[Depends(require_admin)])
def list_tags(problems_only: bool = False, db: Session = Depends(get_db)):
    """Dashboard data. problems_only=true returns just offline / never seen / low battery tags (the alerts)."""
    statuses = [_tag_status(t) for t in db.query(Tag).order_by(Tag.hardware_id)]
    if problems_only:
        statuses = [s for s in statuses if s.status != "online" or s.low_battery]
    return statuses


@router.post("/admin/tags/{hardware_id}/enabled", response_model=TagStatus, tags=["Admin"],
             dependencies=[Depends(require_admin)])
def set_tag_enabled(hardware_id: str, enabled: bool, db: Session = Depends(get_db)):
    """Turn a tag off (e.g. suspected tampering) so the server stops trusting it."""
    tag = db.query(Tag).filter(Tag.hardware_id == hardware_id).first()
    if tag is None:
        raise HTTPException(404, "Tag not found")
    tag.enabled = enabled
    db.commit()
    return _tag_status(tag)


@router.post("/telemetry", status_code=202, tags=["Access points"])
def telemetry(body: TelemetryIn, x_ap_key: str = Header(..., description="Access point API key"),
              db: Session = Depends(get_db)):
    """Wi-Fi access points report which tags they can hear (health monitoring only)."""
    if x_ap_key not in ACCESS_POINT_KEYS:
        raise HTTPException(401, "Unknown access point")
    by_hw = {t.hardware_id: t for t in db.query(Tag).filter(Tag.hardware_id.in_([r.hardware_id for r in body.readings]))}
    now = datetime.now(timezone.utc)
    unknown = []
    for r in body.readings:
        tag = by_hw.get(r.hardware_id)
        if tag is None:
            unknown.append(r.hardware_id)
            continue
        tag.last_seen, tag.last_access_point = now, body.access_point_id
        if r.rssi is not None:
            tag.last_rssi = r.rssi
        if r.battery_percent is not None:
            tag.battery_percent = r.battery_percent
    db.commit()
    return {"updated": len(body.readings) - len(unknown), "unknown_tags": unknown}
