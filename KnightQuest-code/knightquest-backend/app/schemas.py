"""Request and response shapes. Field limits here double as input validation (slide 11)."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str | None = Field(default=None, max_length=200,
                                 description="Only for admins, and only when the server has an admin password set")


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    display_name: str


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: str


class RoomOut(BaseModel):
    id: int
    number: str
    name: str
    kind: str
    building: str
    floor_level: int
    node_id: int


class TagReading(BaseModel):
    broadcast_id: str = Field(min_length=16, max_length=16, pattern=r"^[0-9a-fA-F]+$")
    rssi: int = Field(ge=-120, le=0, description="Signal strength in dBm, e.g. -60")


class LocateRequest(BaseModel):
    readings: list[TagReading] = Field(min_length=1, max_length=50)


class SignCheckIn(BaseModel):
    code: str = Field(min_length=16, max_length=16, pattern=r"^[0-9a-fA-F]+$",
                      description="The code from a room sign's QR code")


class LocateResponse(BaseModel):
    node_id: int
    label: str
    floor_id: int
    floor_level: int
    building: str
    x: float
    y: float
    confidence: Literal["high", "medium", "low"]
    tags_used: int
    tags_rejected: int


class RouteRequest(BaseModel):
    """Start from a located node (from /locate) or from a room. Go to a room."""
    from_node_id: int | None = None
    from_room_id: int | None = None
    to_room_id: int
    accessible_only: bool = False
    alternates: int = Field(default=2, ge=0, le=3)

    @model_validator(mode="after")
    def one_start(self):
        if (self.from_node_id is None) == (self.from_room_id is None):
            raise ValueError("Give exactly one of from_node_id or from_room_id")
        return self


class RouteStep(BaseModel):
    instruction: str
    maneuver: Literal["walk", "turn_left", "turn_right", "stairs", "elevator", "arrive"]
    distance_m: float
    floor_level: int = Field(description="Floor you are on when the step starts")
    to_floor_level: int | None = Field(default=None, description="Only for stairs and elevator steps")
    floor_change: bool = False
    start_index: int = Field(description="Index into the route's path where this step starts")
    end_index: int = Field(description="Index into the route's path where this step ends")


class PathPoint(BaseModel):
    node_id: int
    x: float
    y: float
    floor_id: int
    floor_level: int
    kind: str
    label: str


class Route(BaseModel):
    distance_m: float
    estimated_seconds: int
    steps: list[RouteStep]
    path: list[PathPoint]


class RouteResponse(BaseModel):
    destination: RoomOut
    accessible_only: bool
    routes: list[Route]


class FeedbackIn(BaseModel):
    category: Literal["bug", "wrong_directions", "question", "suggestion"]
    message: str = Field(min_length=1, max_length=2000)


class FeedbackOut(BaseModel):
    id: int
    category: str
    message: str
    status: str
    created_at: datetime


TIME_OF_DAY = r"^([01]\d|2[0-3]):[0-5]\d$"


class ScheduleIn(BaseModel):
    """A class in the user's weekly schedule. Each part is checked separately (slide 24)."""
    course: str = Field(min_length=1, max_length=40, description="e.g. CHEM 1211")
    title: str = Field(default="", max_length=120)
    room_id: int
    days: list[int] = Field(min_length=1, max_length=7, description="1 = Monday ... 7 = Sunday")
    start_time: str = Field(pattern=TIME_OF_DAY, description="24-hour, e.g. 09:30")
    end_time: str = Field(pattern=TIME_OF_DAY)

    @field_validator("course", "title")
    @classmethod
    def trimmed(cls, value: str) -> str:
        return value.strip()

    @field_validator("days")
    @classmethod
    def real_days(cls, days: list[int]) -> list[int]:
        if any(day < 1 or day > 7 for day in days):
            raise ValueError("Days go from 1 (Monday) to 7 (Sunday)")
        return sorted(set(days))

    @model_validator(mode="after")
    def sensible(self):
        if not self.course:
            raise ValueError("Enter the course, like CHEM 1211")
        if self.end_time <= self.start_time:
            raise ValueError("The class has to end after it starts")
        return self


class ScheduleOut(BaseModel):
    id: int
    course: str
    title: str
    days: list[int]
    start_time: str
    end_time: str
    room: RoomOut


class TelemetryReading(BaseModel):
    hardware_id: str = Field(max_length=50)
    rssi: int | None = Field(default=None, ge=-120, le=0, description="Leave out for a tag's own heartbeat")
    battery_percent: int | None = Field(default=None, ge=0, le=100)


class TelemetryIn(BaseModel):
    access_point_id: str = Field(max_length=50)
    readings: list[TelemetryReading] = Field(max_length=500)


class TagStatus(BaseModel):
    hardware_id: str
    location: str
    floor_level: int
    status: Literal["online", "offline", "never_seen", "disabled"]
    battery_percent: int | None
    low_battery: bool
    last_seen: datetime | None
    last_rssi: int | None
    last_access_point: str | None


class SimulateScanRequest(BaseModel):
    floor_id: int
    x: float = Field(ge=-10_000, le=10_000, description="Meters east, in the campus map's coordinates")
    y: float = Field(ge=-10_000, le=10_000, description="Meters north")


class SimulateScanResponse(BaseModel):
    readings: list[TagReading]


class TagProvision(BaseModel):
    """Everything a sign or tag needs to start broadcasting its rotating code."""
    hardware_id: str
    secret: str
    window_seconds: int
    label: str = Field(description="Shown big on a sign, e.g. the room number")
    name: str
    building: str
    floor_name: str


# ---- Admin map editor ------------------------------------------------------------

PlaceKind = Literal["room", "hallway", "stairs", "elevator", "entrance"]
RoomKind = Literal["classroom", "office", "lab", "restroom", "other"]
ROOM_NUMBER = r"^[A-Za-z0-9][A-Za-z0-9 .-]*$"
HARDWARE_ID = r"^[A-Za-z0-9_.-]+$"
BUILDING_CODE = r"^[A-Za-z0-9-]+$"


def meters(**kwargs):
    """A map coordinate: meters east (x) or north (y) on the campus grid."""
    return Field(ge=-10_000, le=10_000, **kwargs)


class EditorModel(BaseModel):
    """Trims spaces off every text field before checking it."""
    model_config = ConfigDict(str_strip_whitespace=True)


class BuildingIn(EditorModel):
    name: str = Field(min_length=1, max_length=200, description="e.g. Professional Sciences Center")
    code: str = Field(min_length=1, max_length=20, pattern=BUILDING_CODE, description="Short code used in tag IDs, e.g. PSC")


class BuildingChanges(EditorModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    code: str | None = Field(default=None, min_length=1, max_length=20, pattern=BUILDING_CODE)


class FloorIn(EditorModel):
    level: int = Field(ge=-10, le=200, description="1 = ground floor. Decides 'up' and 'down' in directions")
    name: str = Field(default="", max_length=100, description="Leave blank for 'Floor <level>'")


class FloorChanges(EditorModel):
    level: int | None = Field(default=None, ge=-10, le=200)
    name: str | None = Field(default=None, min_length=1, max_length=100)


class RoomDetails(EditorModel):
    number: str = Field(min_length=1, max_length=20, pattern=ROOM_NUMBER, description="e.g. 110 or 2R")
    name: str = Field(default="", max_length=200, description="Leave blank to name it after its type and number")
    kind: RoomKind = "classroom"


class RoomChanges(EditorModel):
    number: str | None = Field(default=None, min_length=1, max_length=20, pattern=ROOM_NUMBER)
    name: str | None = Field(default=None, max_length=200)
    kind: RoomKind | None = None


class PlaceIn(EditorModel):
    """A new place on a floor. Rooms need their room details; other places just a name."""
    floor_id: int
    kind: PlaceKind
    x: float = meters()
    y: float = meters()
    label: str = Field(default="", max_length=100, description="Ignored for rooms, which are named by their number")
    room: RoomDetails | None = None
    connect_to: list[int] = Field(default_factory=list, max_length=4,
                                  description="Places on the same floor to add walkways to")
    tag: bool = Field(default=False, description="Add a Knights Tag here")
    tag_hardware_id: str | None = Field(default=None, min_length=1, max_length=50, pattern=HARDWARE_ID,
                                        description="Leave out to have one made up")

    @model_validator(mode="after")
    def room_details_for_rooms(self):
        if self.kind == "room" and self.room is None:
            raise ValueError("A room needs its room number")
        if self.kind != "room" and self.room is not None:
            raise ValueError("Only rooms have room details")
        return self


class PlaceChanges(EditorModel):
    x: float | None = meters(default=None)
    y: float | None = meters(default=None)
    label: str | None = Field(default=None, max_length=100)
    room: RoomChanges | None = None


class PlaceOut(BaseModel):
    id: int
    floor_id: int
    kind: str
    x: float
    y: float
    label: str
    tag: str | None


class TagIn(EditorModel):
    hardware_id: str | None = Field(default=None, min_length=1, max_length=50, pattern=HARDWARE_ID,
                                    description="Leave out to have one made up")


class WalkwayIn(BaseModel):
    """Joins two places. On one floor it's a walkway; between floors it must be stairs to stairs or elevator to elevator."""
    a_id: int
    b_id: int
    accessible: bool = Field(default=True, description="False if this walkway has steps. Ignored between floors")

    @model_validator(mode="after")
    def two_places(self):
        if self.a_id == self.b_id:
            raise ValueError("A walkway needs two different places")
        return self


class WalkwayChanges(BaseModel):
    accessible: bool


class WalkwayOut(BaseModel):
    id: int
    a: int
    b: int
    kind: str
    distance_m: float
    accessible: bool


class SplitAt(BaseModel):
    x: float = meters()
    y: float = meters()


class MapProblem(BaseModel):
    severity: Literal["error", "warning", "info"]
    message: str
    building_id: int
    floor_id: int | None = None
    node_id: int | None = None
