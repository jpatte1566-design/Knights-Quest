"""Route finding: A* over the campus graph, plus alternates and turn-by-turn steps."""
import heapq
import math
from dataclasses import dataclass, field

from sqlalchemy.orm import Session, joinedload

from .config import WALKING_SPEED
from .models import Edge, Node

ALTERNATE_PENALTY = 3.0       # multiply the cost of edges already used, to find a different path
ALTERNATE_MAX_STRETCH = 1.6   # drop alternates more than 60% longer than the best route
TURN_THRESHOLD_DEG = 30

# What changing one floor "costs", in meters of walking: a flight of stairs is
# about 15 m, and waiting for and riding the elevator is slower, about 25 m.
FLOOR_CHANGE_M = {"stairs": 15.0, "elevator": 25.0}


def edge_length(kind: str, a: Node, b: Node) -> float:
    """How long a connection counts as when planning routes.

    Never shorter than the straight line between its ends, so the A* estimate
    below never overestimates and A* stays exact.
    """
    flat = math.hypot(a.x - b.x, a.y - b.y)
    if kind == "walk":
        return flat
    return flat + FLOOR_CHANGE_M[kind] * abs(a.floor.level - b.floor.level)


@dataclass
class Graph:
    nodes: dict[int, Node]
    adj: dict[int, list[tuple[int, Edge]]] = field(default_factory=dict)


def load_graph(db: Session, accessible_only: bool = False) -> Graph:
    """Load the walkable graph. Beta: loads every campus; fine for one campus."""
    nodes = {n.id: n for n in db.query(Node).options(joinedload(Node.floor))}
    graph = Graph(nodes=nodes, adj={nid: [] for nid in nodes})
    q = db.query(Edge)
    if accessible_only:
        q = q.filter(Edge.accessible.is_(True))
    for e in q:
        graph.adj[e.a_id].append((e.b_id, e))
        graph.adj[e.b_id].append((e.a_id, e))
    return graph


def _straight_line(a: Node, b: Node) -> float:
    # Never overestimates, because every edge is at least as long as the straight
    # line between its ends (floor changes cost extra on top), so A* stays exact.
    return math.hypot(a.x - b.x, a.y - b.y)


def astar(graph: Graph, start: int, goal: int, penalties: dict[int, float] | None = None) -> list[int] | None:
    penalties = penalties or {}
    goal_node = graph.nodes[goal]
    open_heap = [(0.0, start)]
    came_from: dict[int, tuple[int, Edge]] = {}
    cost = {start: 0.0}
    closed: set[int] = set()
    while open_heap:
        _, current = heapq.heappop(open_heap)
        if current == goal:
            path = [goal]
            while path[-1] != start:
                path.append(came_from[path[-1]][0])
            return path[::-1]
        if current in closed:
            continue
        closed.add(current)
        for neighbor, edge in graph.adj[current]:
            new_cost = cost[current] + edge.distance * penalties.get(edge.id, 1.0)
            if new_cost < cost.get(neighbor, math.inf):
                cost[neighbor] = new_cost
                came_from[neighbor] = (current, edge)
                heapq.heappush(open_heap, (new_cost + _straight_line(graph.nodes[neighbor], goal_node), neighbor))
    return None


def _edge_between(graph: Graph, a: int, b: int) -> Edge:
    return min((e for n, e in graph.adj[a] if n == b), key=lambda e: e.distance)


def path_length(graph: Graph, path: list[int]) -> float:
    return sum(_edge_between(graph, a, b).distance for a, b in zip(path, path[1:]))


def find_routes(graph: Graph, start: int, goal: int, alternates: int = 2) -> list[list[int]]:
    """Best route first, then up to `alternates` noticeably different ones."""
    best = astar(graph, start, goal)
    if best is None:
        return []
    routes = [best]
    best_len = path_length(graph, best)
    penalties: dict[int, float] = {}
    for _ in range(alternates * 3):
        if len(routes) > alternates:
            break
        for a, b in zip(routes[-1], routes[-1][1:]):
            e = _edge_between(graph, a, b)
            penalties[e.id] = penalties.get(e.id, 1.0) * ALTERNATE_PENALTY
        candidate = astar(graph, start, goal, penalties)
        if candidate is None or candidate in routes:
            continue
        if path_length(graph, candidate) <= best_len * ALTERNATE_MAX_STRETCH:
            routes.append(candidate)
    return routes


def _turn(prev: Node, here: Node, nxt: Node) -> str | None:
    """'left', 'right' or None (straight), assuming +y is north on the map."""
    ax, ay = here.x - prev.x, here.y - prev.y
    bx, by = nxt.x - here.x, nxt.y - here.y
    if (ax == ay == 0) or (bx == by == 0):
        return None
    angle = math.degrees(math.atan2(ax * by - ay * bx, ax * bx + ay * by))
    if abs(angle) < TURN_THRESHOLD_DEG:
        return None
    return "left" if angle > 0 else "right"


def describe(graph: Graph, path: list[int]) -> dict:
    """Turn a list of node IDs into distance, time, points and plain-English steps.

    Each step records which slice of `path` it covers (start_index..end_index)
    and the floor it starts on, so an app can highlight that step on the map.
    Steps are contiguous: each one starts where the previous one ended.
    """
    n = graph.nodes
    steps: list[dict] = []
    walked = 0.0
    walk_start = 0

    def flush_walk(end_index: int, turn: str | None = None):
        nonlocal walked, walk_start
        if walked > 0:
            steps.append({
                "instruction": f"Walk {round(walked)} m" + (f", then turn {turn}" if turn else ""),
                "maneuver": f"turn_{turn}" if turn else "walk",
                "distance_m": round(walked, 1),
                "floor_level": n[path[walk_start]].floor.level,
                "start_index": walk_start,
                "end_index": end_index,
            })
        walked = 0.0
        walk_start = end_index

    for i, (a, b) in enumerate(zip(path, path[1:])):
        edge = _edge_between(graph, a, b)
        if edge.kind in ("stairs", "elevator"):
            flush_walk(i)
            here, there = n[a].floor, n[b].floor
            direction = "up" if there.level > here.level else "down"
            how = "Take the stairs" if edge.kind == "stairs" else "Take the elevator"
            steps.append({
                "instruction": f"{how} {direction} to {there.name}",
                "maneuver": edge.kind,
                "distance_m": round(edge.distance, 1),
                "floor_level": here.level,
                "to_floor_level": there.level,
                "floor_change": True,
                "start_index": i,
                "end_index": i + 1,
            })
            walk_start = i + 1
            continue
        walked += edge.distance
        if i + 2 < len(path):
            nxt = path[i + 2]
            if _edge_between(graph, b, nxt).kind == "walk":
                turn = _turn(n[a], n[b], n[nxt])
                if turn:
                    flush_walk(i + 1, turn)

    last = len(path) - 1
    flush_walk(last)
    steps.append({
        "instruction": f"You have arrived at {n[path[-1]].label}",
        "maneuver": "arrive",
        "distance_m": 0,
        "floor_level": n[path[-1]].floor.level,
        "start_index": last,
        "end_index": last,
    })

    total = path_length(graph, path)
    return {
        "distance_m": round(total, 1),
        "estimated_seconds": round(total / WALKING_SPEED),
        "steps": steps,
        "path": [
            {"node_id": nid, "x": n[nid].x, "y": n[nid].y, "floor_id": n[nid].floor_id,
             "floor_level": n[nid].floor.level, "kind": n[nid].kind, "label": n[nid].label}
            for nid in path
        ],
    }
