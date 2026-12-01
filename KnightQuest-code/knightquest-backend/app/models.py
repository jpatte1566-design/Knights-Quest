"""Database tables.

The campus is stored as a graph: every spot a person can stand (a room door,
a hallway intersection, stairs, an elevator, an entrance) is a Node, and every
walkable connection between two spots is an Edge with a length in meters.
All nodes on a campus share one x/y coordinate system (meters), so floors
stacked on top of each other line up.
"""
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Stores times in UTC and always hands them back with the timezone attached.

    SQLite forgets timezones, and a time without one gets shown in the wrong
    timezone by browsers ("5 hours ago" for something that just happened).
    """
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return value.astimezone(timezone.utc) if value is not None and value.tzinfo else value

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


class Institution(Base):
    __tablename__ = "institutions"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    campuses: Mapped[list["Campus"]] = relationship(back_populates="institution")


class Campus(Base):
    __tablename__ = "campuses"
    id: Mapped[int] = mapped_column(primary_key=True)
    institution_id: Mapped[int] = mapped_column(ForeignKey("institutions.id"))
    name: Mapped[str] = mapped_column(String(200))
    institution: Mapped[Institution] = relationship(back_populates="campuses")
    buildings: Mapped[list["Building"]] = relationship(back_populates="campus")


class Building(Base):
    __tablename__ = "buildings"
    id: Mapped[int] = mapped_column(primary_key=True)
    campus_id: Mapped[int] = mapped_column(ForeignKey("campuses.id"))
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    campus: Mapped[Campus] = relationship(back_populates="buildings")
    floors: Mapped[list["Floor"]] = relationship(back_populates="building", order_by="Floor.level")


class Floor(Base):
    __tablename__ = "floors"
    id: Mapped[int] = mapped_column(primary_key=True)
    building_id: Mapped[int] = mapped_column(ForeignKey("buildings.id"))
    level: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(100))
    building: Mapped[Building] = relationship(back_populates="floors")


class Node(Base):
    __tablename__ = "nodes"
    id: Mapped[int] = mapped_column(primary_key=True)
    floor_id: Mapped[int] = mapped_column(ForeignKey("floors.id"))
    x: Mapped[float] = mapped_column(Float)
    y: Mapped[float] = mapped_column(Float)
    # room | hallway | stairs | elevator | entrance
    kind: Mapped[str] = mapped_column(String(20))
    label: Mapped[str] = mapped_column(String(100))
    floor: Mapped[Floor] = relationship()


class Edge(Base):
    """A two-way walkable connection between nodes."""
    __tablename__ = "edges"
    id: Mapped[int] = mapped_column(primary_key=True)
    a_id: Mapped[int] = mapped_column(ForeignKey("nodes.id"))
    b_id: Mapped[int] = mapped_column(ForeignKey("nodes.id"))
    distance: Mapped[float] = mapped_column(Float)
    # False for stairs, so accessible routes skip them.
    accessible: Mapped[bool] = mapped_column(Boolean, default=True)
    # walk | stairs | elevator
    kind: Mapped[str] = mapped_column(String(20), default="walk")


class Room(Base):
    __tablename__ = "rooms"
    id: Mapped[int] = mapped_column(primary_key=True)
    building_id: Mapped[int] = mapped_column(ForeignKey("buildings.id"))
    node_id: Mapped[int] = mapped_column(ForeignKey("nodes.id"))
    number: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    # classroom | office | lab | restroom | other
    kind: Mapped[str] = mapped_column(String(20), default="classroom")
    building: Mapped[Building] = relationship()
    node: Mapped[Node] = relationship()


class Tag(Base):
    """A Knights Tag: a BLE beacon mounted behind a room-number sign."""
    __tablename__ = "tags"
    id: Mapped[int] = mapped_column(primary_key=True)
    hardware_id: Mapped[str] = mapped_column(String(50), unique=True)
    node_id: Mapped[int] = mapped_column(ForeignKey("nodes.id"))
    # Shared secret the tag uses to generate its rotating broadcast ID.
    # Never returned by the API.
    secret: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    battery_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_seen: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_rssi: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_access_point: Mapped[str | None] = mapped_column(String(50), nullable=True)
    node: Mapped[Node] = relationship()


class User(Base):
    """Only the identity from the school login. No location history is ever stored."""
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    # student | faculty | admin
    role: Mapped[str] = mapped_column(String(20), default="student")


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    # bug | wrong_directions | question | suggestion
    category: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(Text)
    # open | resolved
    status: Mapped[str] = mapped_column(String(20), default="open")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class ScheduleEntry(Base):
    """One class in a user's weekly schedule (the calendar from slide 26). Only its owner can see it."""
    __tablename__ = "schedule_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"))
    course: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(120), default="")
    # Weekdays as digits, Monday = 1 ... Sunday = 7. "135" means Monday, Wednesday and Friday.
    days: Mapped[str] = mapped_column(String(7))
    start_time: Mapped[str] = mapped_column(String(5))  # 24-hour "HH:MM"
    end_time: Mapped[str] = mapped_column(String(5))
    room: Mapped[Room] = relationship()
