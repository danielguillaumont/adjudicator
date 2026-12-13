"""Paths to tier 0: who holds, or can obtain, a tier-0 role, and how (v4 M2, ADR 0030).

Pure and deterministic. The input is a small "can become" graph built from one identity
snapshot: an edge A -> B means that whoever controls A can act as B. A breadth-first
search backwards from the tier-0 targets gives every principal with a route, and the
shortest route for each, as plain-English steps.

Edges:

- **member of** a group: a member has what the group holds.
- **owner of** a group: an owner can add themself as a member.
- **owner of** an app: an owner can add a credential to its registration and act as it.
- **can act as** any app holding a tier-0 permission: holders of Application
  Administrator or Cloud Application Administrator can add credentials to any app.

Targets (tier 0):

- an active or PIM-eligible assignment of Global Administrator, Privileged Role
  Administrator or Privileged Authentication Administrator, at directory scope;
- a service principal holding a tier-0-equivalent Microsoft Graph application
  permission (``workload.TIER0_APP_PERMISSIONS``).

Out of scope: Azure resource (ARM) paths, hybrid (on-premises) paths, and attacks that
need a vulnerability. For those, use a general attack-path tool such as BloodHound.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Final, Literal

TIER0_ROLES: Final[dict[str, str]] = {
    "62e90394-69f5-4237-9190-012177145e10": "Global Administrator",
    "e8611ab8-c189-46e8-94e1-60213ab1f814": "Privileged Role Administrator",
    "7be44c8a-adaf-4e2a-84d6-ab2649e08a13": "Privileged Authentication Administrator",
}
# Roles that can add credentials to any app registration or service principal.
APP_CONTROL_ROLES: Final[dict[str, str]] = {
    "9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3": "Application Administrator",
    "158c047a-c907-4556-b7ef-446551a6b5f7": "Cloud Application Administrator",
}

Relation = Literal["member of", "owner of", "owns app", "can act as"]


@dataclass(frozen=True)
class Node:
    key: str
    label: str
    kind: str  # member, guest, group, service_principal


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    relation: Relation


@dataclass(frozen=True)
class Target:
    """Why a node is tier 0 by itself."""

    node: str
    reason: str


@dataclass(frozen=True)
class Step:
    source: str
    relation: str
    target: str


@dataclass(frozen=True)
class Path:
    node: Node
    steps: list[Step]
    reason: str  # what the last node holds

    @property
    def direct(self) -> bool:
        return not self.steps

    def sentence(self) -> str:
        """One line: 'A member of B; B holds Global Administrator (active).'"""
        if not self.steps:
            return f"{self.node.label}: {self.reason}"
        parts = [f"{s.source} {s.relation} {s.target}" for s in self.steps]
        return f"{'; '.join(parts)}; {self.steps[-1].target}: {self.reason}"


@dataclass
class Graph:
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    targets: dict[str, Target] = field(default_factory=dict)

    def add_node(self, key: str, label: str, kind: str) -> None:
        self.nodes.setdefault(key, Node(key, label, kind))

    def add_edge(self, source: str, target: str, relation: Relation) -> None:
        if source != target and source in self.nodes and target in self.nodes:
            self.edges.append(Edge(source, target, relation))

    def add_target(self, node: str, reason: str) -> None:
        if node in self.nodes and node not in self.targets:
            self.targets[node] = Target(node, reason)


_KIND_ORDER: Final = {"service_principal": 0, "group": 1, "member": 2, "guest": 3}


def find_paths(graph: Graph) -> list[Path]:
    """The shortest route to tier 0 for every node that has one, direct holders first."""
    incoming: dict[str, list[Edge]] = {}
    for edge in sorted(graph.edges, key=lambda e: (e.target, e.source, e.relation)):
        incoming.setdefault(edge.target, []).append(edge)
    # next_hop[node] = the edge that leads one step closer to a target.
    next_hop: dict[str, Edge | None] = {}
    queue: deque[str] = deque()
    for node in sorted(graph.targets):
        next_hop[node] = None
        queue.append(node)
    while queue:
        current = queue.popleft()
        for edge in incoming.get(current, []):
            if edge.source not in next_hop:
                next_hop[edge.source] = edge
                queue.append(edge.source)

    paths = []
    for key, hop in next_hop.items():
        steps: list[Step] = []
        seen = {key}
        while hop is not None:
            steps.append(
                Step(graph.nodes[hop.source].label, hop.relation, graph.nodes[hop.target].label)
            )
            if hop.target in seen:  # pragma: no cover - BFS never revisits
                break
            seen.add(hop.target)
            hop = next_hop[hop.target]
        last = _last_node(graph, key, next_hop)
        paths.append(Path(graph.nodes[key], steps, graph.targets[last].reason))
    paths.sort(key=lambda p: (len(p.steps), _KIND_ORDER.get(p.node.kind, 9), p.node.label.lower()))
    return paths


def _last_node(graph: Graph, start: str, next_hop: Mapping[str, Edge | None]) -> str:
    node = start
    hop = next_hop[node]
    while hop is not None:
        node = hop.target
        hop = next_hop[node]
    return node


def build_graph(
    *,
    principals: Iterable[tuple[str, str, str]],
    role_grants: Iterable[tuple[str, str, str, str]],
    group_members: Iterable[tuple[str, str]],
    group_owners: Iterable[tuple[str, str]],
    app_owners: Iterable[tuple[str, str]],
    tier0_apps: Mapping[str, list[str]],
) -> Graph:
    """A graph from plain tuples.

    ``principals``: (key, label, kind). ``role_grants``: (principal key, role template
    id, assignment type "active" or "eligible", directory scope). ``group_members`` and
    ``group_owners``: (principal key, group key). ``app_owners``: (owner key, service
    principal key). ``tier0_apps``: service principal key -> its tier-0 permissions.
    """
    graph = Graph()
    for key, label, kind in principals:
        graph.add_node(key, label, kind)
    app_controllers: list[tuple[str, str]] = []
    for principal, template, assignment, scope in role_grants:
        if scope != "/":
            continue  # scoped to an administrative unit or app: not tenant-wide
        role = TIER0_ROLES.get(template)
        if role:
            how = "eligible (PIM)" if assignment == "eligible" else "active"
            graph.add_target(principal, f"holds {role} ({how})")
        controller = APP_CONTROL_ROLES.get(template)
        if controller:
            app_controllers.append((principal, controller))
    for sp, permissions in sorted(tier0_apps.items()):
        graph.add_target(
            sp, f"holds {', '.join(sorted(permissions))} (as good as Global Administrator)"
        )
    for member, group in group_members:
        graph.add_edge(member, group, "member of")
    for owner, group in group_owners:
        graph.add_edge(owner, group, "owner of")
    for owner, sp in app_owners:
        graph.add_edge(owner, sp, "owns app")
    for principal, _role in app_controllers:
        for sp in sorted(tier0_apps):
            graph.add_edge(principal, sp, "can act as")
    return graph
