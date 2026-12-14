"""The workflow as a graph: nodes, connections and a safe execution order.

The executor does not follow edges on the fly. It asks the graph for one order in
which every node comes after the nodes that feed it. That gives correct behaviour
at a join (two branches into one node) and makes a loop impossible to run by
accident: a cycle is reported as an error.

Plain Python, no Qt.
"""
from __future__ import annotations


class GraphError(ValueError):
    """The nodes and connections cannot form a runnable workflow."""


class Graph:
    def __init__(self, nodes: list[dict], edges: list[dict]):
        self.nodes: dict[str, dict] = {}
        for node in nodes or []:
            node_id = str(node.get("id") or "")
            if not node_id:
                raise GraphError("A node has no id.")
            if node_id in self.nodes:
                raise GraphError(f"Node id {node_id} is used twice.")
            self.nodes[node_id] = node
        self.edges = [dict(e) for e in (edges or [])]
        self.outgoing: dict[str, list[dict]] = {n: [] for n in self.nodes}
        self.incoming: dict[str, list[dict]] = {n: [] for n in self.nodes}
        for edge in self.edges:
            src, dst = str(edge.get("from") or ""), str(edge.get("to") or "")
            if src not in self.nodes or dst not in self.nodes:
                raise GraphError(f"The connection {src or '?'} → {dst or '?'} points at a missing node.")
            self.outgoing[src].append(edge)
            self.incoming[dst].append(edge)

    # -- nodes
    def node(self, node_id: str) -> dict:
        try:
            return self.nodes[node_id]
        except KeyError:
            raise GraphError(f"There is no node with id {node_id}.") from None

    def __contains__(self, node_id: str) -> bool:
        return node_id in self.nodes

    def __len__(self) -> int:
        return len(self.nodes)

    @property
    def ids(self) -> list[str]:
        return list(self.nodes)

    def entry_nodes(self) -> list[str]:
        """Nodes with no input: the places a run can start."""
        return [n for n in self.nodes if not self.incoming[n]]

    def trigger_nodes(self) -> list[dict]:
        """Nodes marked as a trigger (or the entry nodes when none is marked)."""
        marked = [n for n in self.nodes.values() if n.get("trigger")]
        return marked or [self.nodes[n] for n in self.entry_nodes()]

    def start_node(self) -> dict | None:
        """The node a run starts from: the trigger furthest left on the canvas."""
        triggers = self.trigger_nodes()
        if not triggers:
            return None
        return sorted(triggers, key=lambda n: (float(n.get("x") or 0), n["id"]))[0]

    # -- edges
    def successors(self, node_id: str, port: int | None = None) -> list[tuple[int, str]]:
        """(port, target id) of the connections out of a node, optionally on one port."""
        return [(int(e.get("port", 0)), e["to"]) for e in self.outgoing.get(node_id, [])
                if port is None or int(e.get("port", 0)) == int(port)]

    def predecessors(self, node_id: str) -> list[tuple[int, str]]:
        return [(int(e.get("port", 0)), e["from"]) for e in self.incoming.get(node_id, [])]

    # -- order
    def topological_order(self) -> list[str]:
        """Every node once, after the nodes that feed it. Raises on a cycle."""
        waiting = {n: len(self.incoming[n]) for n in self.nodes}
        ready = [n for n in self.nodes if waiting[n] == 0]
        order: list[str] = []
        while ready:
            node_id = ready.pop(0)
            order.append(node_id)
            for edge in self.outgoing[node_id]:
                target = edge["to"]
                waiting[target] -= 1
                if waiting[target] == 0:
                    ready.append(target)
        if len(order) != len(self.nodes):
            left = [n for n in self.nodes if n not in order]
            raise GraphError("The workflow has a loop through: " + ", ".join(left)
                             + ". Loops are not supported yet.")
        return order

    def reachable_from(self, start: str | None) -> set[str]:
        """Every node that the run can reach from ``start`` (the start node included)."""
        if start is None or start not in self.nodes:
            return set()
        seen, queue = {start}, [start]
        while queue:
            node_id = queue.pop(0)
            for _port, target in self.successors(node_id):
                if target not in seen:
                    seen.add(target)
                    queue.append(target)
        return seen

    def unreachable_from(self, start: str | None) -> list[str]:
        reachable = self.reachable_from(start)
        return [n for n in self.nodes if n not in reachable]
