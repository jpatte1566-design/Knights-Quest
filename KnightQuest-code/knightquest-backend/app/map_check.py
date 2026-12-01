"""Checks a campus map for mistakes an admin would want to fix.

Run after every change in the map editor, so problems show up as the admin
works: a room nobody can walk to, a room only reachable by stairs (so
accessible routes can't get there), a building without an entrance, the same
room number twice, or a room without a Knights Tag.

Each building is checked from its entrances. Without an entrance, it's checked
from its biggest connected group of places, so places cut off from the rest
still show up.
"""
from collections import defaultdict, deque

from .models import Building, Edge, Node, Room

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def _reachable(starts: list[int], neighbors: dict[int, set[int]]) -> set[int]:
    seen = set(starts)
    queue = deque(starts)
    while queue:
        for nxt in neighbors[queue.popleft()]:
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def _biggest_group(places: list[Node], neighbors: dict[int, set[int]]) -> set[int]:
    best: set[int] = set()
    left = {n.id for n in places}
    while left:
        group = _reachable([left.pop()], neighbors)
        left -= group
        if len(group) > len(best):
            best = group
    return best


def check_map(buildings: list[Building], nodes: list[Node], edges: list[Edge], rooms: list[Room],
              tagged: set[int]) -> list[dict]:
    """Problems with the map, most serious first. `tagged` holds the IDs of places that have a Knights Tag."""
    neighbors: dict[int, set[int]] = defaultdict(set)
    step_free: dict[int, set[int]] = defaultdict(set)
    for e in edges:
        neighbors[e.a_id].add(e.b_id)
        neighbors[e.b_id].add(e.a_id)
        if e.accessible:
            step_free[e.a_id].add(e.b_id)
            step_free[e.b_id].add(e.a_id)
    room_at = {r.node_id: r for r in rooms}
    problems: list[dict] = []

    for building in buildings:
        floors = {f.id: f for f in building.floors}
        places = [n for n in nodes if n.floor_id in floors]

        def problem(severity: str, message: str, node: Node | None = None) -> None:
            problems.append({"severity": severity, "message": message, "building_id": building.id,
                             "floor_id": node.floor_id if node else None, "node_id": node.id if node else None})

        def name(node: Node) -> str:
            return f"{node.label} on {floors[node.floor_id].name}"

        if not places:
            problem("info", f"{building.name} has no places yet.")
            continue

        entrances = [n.id for n in places if n.kind == "entrance"]
        if entrances:
            reach = _reachable(entrances, neighbors)
            reach_step_free = _reachable(entrances, step_free)
            from_where = "an entrance"
        else:
            problem("error", f"{building.name} has no entrance. Add one, so routes can start at the door "
                             "and the check can make sure every room can be reached from it.")
            reach = _biggest_group(places, neighbors)
            reach_step_free = None
            from_where = "the rest of the building"

        for node in places:
            room = room_at.get(node.id)
            if not neighbors[node.id]:
                problem("error" if room else "warning", f"{name(node)} isn't joined to anything.", node)
            elif node.id not in reach:
                if node.kind != "hallway":
                    problem("error" if room else "warning", f"{name(node)} can't be reached from {from_where}.", node)
            elif reach_step_free is not None and node.id not in reach_step_free and node.kind in ("room", "elevator"):
                problem("warning", f"{name(node)} can only be reached using stairs, so accessible routes "
                                   "can't get there.", node)
            if room and node.id not in tagged:
                problem("info", f"{name(node)} has no Knights Tag, so nobody can scan its sign.", node)

        seen: dict[str, Node] = {}
        for node in places:
            room = room_at.get(node.id)
            if room is None:
                continue
            key = room.number.lower()
            if key in seen:
                problem("error", f"{building.name} has more than one room {room.number}.", node)
            else:
                seen[key] = node

    problems.sort(key=lambda p: SEVERITY_ORDER[p["severity"]])
    return problems
