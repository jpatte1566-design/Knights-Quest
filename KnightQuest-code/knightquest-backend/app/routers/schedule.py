"""The calendar from slide 26: each user's weekly class schedule.

Only the owner can see or change their classes; anyone else gets "not found".
"""
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ..auth import current_user
from ..database import get_db
from ..models import Room, ScheduleEntry, User
from ..schemas import ScheduleIn, ScheduleOut
from .maps import room_out

router = APIRouter(prefix="/me/schedule", tags=["Schedule"])

MAX_CLASSES = 30


def schedule_out(entry: ScheduleEntry) -> ScheduleOut:
    return ScheduleOut(
        id=entry.id, course=entry.course, title=entry.title, days=[int(d) for d in entry.days],
        start_time=entry.start_time, end_time=entry.end_time, room=room_out(entry.room),
    )


def _own_class(db: Session, user: User, entry_id: int) -> ScheduleEntry:
    entry = db.get(ScheduleEntry, entry_id)
    if entry is None or entry.user_id != user.id:
        raise HTTPException(404, "Class not found")
    return entry


def _check_room(db: Session, room_id: int) -> None:
    if db.get(Room, room_id) is None:
        raise HTTPException(422, "That room doesn't exist")


def _apply(entry: ScheduleEntry, body: ScheduleIn) -> None:
    entry.course, entry.title, entry.room_id = body.course, body.title, body.room_id
    entry.days = "".join(str(day) for day in body.days)
    entry.start_time, entry.end_time = body.start_time, body.end_time


@router.get("", response_model=list[ScheduleOut])
def my_schedule(user: User = Depends(current_user), db: Session = Depends(get_db)):
    entries = db.query(ScheduleEntry).filter(ScheduleEntry.user_id == user.id).all()
    entries.sort(key=lambda e: (e.days[0], e.start_time, e.course))
    return [schedule_out(e) for e in entries]


@router.post("", response_model=ScheduleOut, status_code=201)
def add_class(body: ScheduleIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _check_room(db, body.room_id)
    if db.query(ScheduleEntry).filter(ScheduleEntry.user_id == user.id).count() >= MAX_CLASSES:
        raise HTTPException(422, f"You can have up to {MAX_CLASSES} classes")
    entry = ScheduleEntry(user_id=user.id)
    _apply(entry, body)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return schedule_out(entry)


@router.put("/{entry_id}", response_model=ScheduleOut)
def update_class(entry_id: int, body: ScheduleIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    entry = _own_class(db, user, entry_id)
    _check_room(db, body.room_id)
    _apply(entry, body)
    db.commit()
    db.refresh(entry)  # picks up the new room
    return schedule_out(entry)


@router.delete("/{entry_id}", status_code=204)
def delete_class(entry_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_own_class(db, user, entry_id))
    db.commit()
    return Response(status_code=204)
