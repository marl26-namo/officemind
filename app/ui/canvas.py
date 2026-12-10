"""Workflow canvas: dotted scene, n8n-style square nodes, ports, arrowed edges."""
from __future__ import annotations

import math
import uuid

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QFont, QFontMetrics, QPainter, QPainterPath, QPainterPathStroker, QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QGraphicsItem, QGraphicsObject, QGraphicsPathItem, QGraphicsScene, QGraphicsView,
)

from .icons import node_pixmap, pixmap
from ..data.integrations import CATALOG
from .theme import theme

NODE = 76


class PortItem(QGraphicsItem):
    def __init__(self, node: "NodeItem", is_output: bool, index: int = 0, label: str = ""):
        super().__init__(node)
        self.node, self.is_output, self.index, self.label = node, is_output, index, label
        self.hover = False
        self.setAcceptHoverEvents(True)
        self.setZValue(3)

    def boundingRect(self) -> QRectF:
        if self.is_output:
            return QRectF(-9, -9, 54 if not self.label else 88, 18)
        return QRectF(-9, -9, 18, 18)

    def paint(self, p: QPainter, option, widget=None):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ring = theme.color("accent") if self.hover else theme.color("port")
        p.setPen(QPen(ring, 2))
        p.setBrush(theme.color("surface"))
        r = 6 if self.hover else 5
        p.drawEllipse(QPointF(0, 0), r, r)

    def hoverEnterEvent(self, e):
        self.hover = True
        self.update()

    def hoverLeaveEvent(self, e):
        self.hover = False
        self.update()

    def center(self) -> QPointF:
        return self.scenePos()


class EdgeItem(QGraphicsPathItem):
    def __init__(self, src: PortItem, dst: PortItem | None = None):
        super().__init__()
        self.src, self.dst = src, dst
        self.edge_id = "e_" + uuid.uuid4().hex[:10]
        self.end_point = src.center()
        self.preview_point: QPointF | None = None
        self.active = False
        self.setZValue(-1)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.update_path()

    def update_path(self):
        p1 = self.src.center()
        p2 = (self.preview_point if self.preview_point is not None
              else self.dst.center() if self.dst else self.end_point)
        dx = max(abs(p2.x() - p1.x()) * 0.5, 50)
        path = QPainterPath(p1)
        path.cubicTo(p1 + QPointF(dx, 0), p2 - QPointF(dx, 0), p2)
        self.prepareGeometryChange()
        self.setPath(path)

    def boundingRect(self) -> QRectF:
        return super().boundingRect().adjusted(-12, -12, 12, 12)

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(14)
        return stroker.createStroke(self.path())

    def paint(self, p: QPainter, option, widget=None):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = theme.color("accent") if self.isSelected() else (
            theme.color("ok") if self.active else theme.color("edge"))
        pen = QPen(color, 3.0 if self.isSelected() else 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(self.path())
        if self.dst:
            path = self.path()
            tip = path.pointAtPercent(1.0)
            ang = math.radians(path.angleAtPercent(1.0))
            d = QPointF(math.cos(ang), -math.sin(ang))
            n = QPointF(d.y() * -1, d.x())
            base = tip - d * 9
            poly = QPolygonF([tip - d * 5, base + n * 4.5, base - n * 4.5])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawPolygon(poly)


class NodeItem(QGraphicsObject):
    def __init__(self, key: str, name: str | None = None, subtitle: str = "",
                 trigger: bool | None = None, node_id: str | None = None,
                 config: dict | None = None):
        super().__init__()
        it = CATALOG[key]
        self.config: dict = dict(config) if config else {}
        self._press_pos = None
        self.node_id = node_id or "n_" + uuid.uuid4().hex[:10]
        self.key = key
        self.name = name or it.name
        self.subtitle = subtitle or it.name
        self.trigger = ((it.core or it.dynamic) and it.trigger) if trigger is None else trigger
        self.state = "idle"
        self.hover = False
        self.edges: list[EdgeItem] = []
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)
        self.in_port = None if self.trigger else PortItem(self, False)
        outs = it.outputs if it.outputs else ("",)
        self.out_ports = [PortItem(self, True, i, lbl) for i, lbl in enumerate(outs)]
        if self.in_port:
            self.in_port.setPos(0, NODE / 2)
        n = len(self.out_ports)
        for i, port in enumerate(self.out_ports):
            port.setPos(NODE, NODE / 2 + (i - (n - 1) / 2) * 24)

    # --- geometry --------------------------------------------------------
    def sync_size(self) -> None:
        """Repaint after a config change. The box keeps its fixed size."""
        self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(-40, -16, NODE + 40 + 100, NODE + 16 + 60)

    def _body(self) -> QPainterPath:
        w, h = NODE, NODE
        r = 14.0
        rl = 34.0 if self.trigger else 14.0
        p = QPainterPath()
        p.moveTo(rl, 0)
        p.lineTo(w - r, 0)
        p.arcTo(w - 2 * r, 0, 2 * r, 2 * r, 90, -90)
        p.lineTo(w, h - r)
        p.arcTo(w - 2 * r, h - 2 * r, 2 * r, 2 * r, 0, -90)
        p.lineTo(rl, h)
        p.arcTo(0, h - 2 * rl, 2 * rl, 2 * rl, 270, -90)
        p.lineTo(0, rl)
        p.arcTo(0, 0, 2 * rl, 2 * rl, 180, -90)
        p.closeSubpath()
        return p

    def shape(self) -> QPainterPath:
        return self._body()

    def set_state(self, state: str):
        self.state = state
        self.update()

    # --- painting --------------------------------------------------------
    def paint(self, p: QPainter, option, widget=None):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        border, width = theme.color("border_strong"), 1.5
        if self.state != "idle":
            border = theme.color({"running": "warn", "success": "ok", "error": "err"}[self.state])
            width = 2.2
        if self.isSelected():
            border, width = theme.color("accent"), 2.4
        elif self.hover and self.state == "idle":
            border = theme.color("text3")
        p.setPen(QPen(border, width))
        p.setBrush(theme.color("node"))
        p.drawPath(self._body())

        sz = 40
        p.drawPixmap(QRect((NODE - sz) // 2, (NODE - sz) // 2, sz, sz), node_pixmap(self.key, sz))

        if self.trigger:
            p.drawPixmap(QRect(-24, NODE // 2 - 8, 16, 16), pixmap("bolt", theme["accent"], 16))

        # labels
        f = QFont()
        f.setPixelSize(theme.px(12))
        f.setBold(True)
        p.setFont(f)
        p.setPen(theme.color("text"))
        name = QFontMetrics(f).elidedText(self.name, Qt.TextElideMode.ElideRight, NODE + 70)
        p.drawText(QRectF(-35, NODE + 8, NODE + 70, 16), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, name)
        f.setBold(False)
        f.setPixelSize(theme.px(10))
        p.setFont(f)
        p.setPen(theme.color("text3"))
        sub = QFontMetrics(f).elidedText(self.subtitle, Qt.TextElideMode.ElideRight, NODE + 70)
        p.drawText(QRectF(-35, NODE + 25, NODE + 70, 14), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, sub)

        # output labels + dangling "+" stubs
        for port in self.out_ports:
            y = port.pos().y()
            if port.label:
                f.setPixelSize(theme.px(10))
                p.setFont(f)
                p.setPen(theme.color("text3"))
                p.drawText(QRectF(NODE + 9, y - 8, 36, 16),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, port.label)
            if not any(e.src is port for e in self.edges):
                x0 = NODE + (40 if port.label else 6)
                p.setPen(QPen(theme.color("edge"), 2))
                p.drawLine(QPointF(x0, y), QPointF(x0 + 18, y))
                box = QRectF(x0 + 18, y - 10, 20, 20)
                p.setBrush(theme.color("surface"))
                p.setPen(QPen(theme.color("border_strong"), 1.5))
                p.drawRoundedRect(box, 6, 6)
                p.setPen(QPen(theme.color("text2"), 1.8))
                c = box.center()
                p.drawLine(QPointF(c.x() - 4, c.y()), QPointF(c.x() + 4, c.y()))
                p.drawLine(QPointF(c.x(), c.y() - 4), QPointF(c.x(), c.y() + 4))

        # state badge
        if self.state != "idle":
            col = theme.color({"running": "warn", "success": "ok", "error": "err"}[self.state])
            c = QPointF(NODE - 3, 3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(c, 9, 9)
            pen = QPen(Qt.GlobalColor.white, 2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            if self.state == "success":
                p.drawPolyline(QPolygonF([c + QPointF(-3.5, 0.5), c + QPointF(-1, 3), c + QPointF(3.5, -2.5)]))
            elif self.state == "error":
                p.drawLine(c + QPointF(-3, -3), c + QPointF(3, 3))
                p.drawLine(c + QPointF(3, -3), c + QPointF(-3, 3))
            else:
                p.drawPoint(c + QPointF(-3.5, 0))
                p.drawPoint(c)
                p.drawPoint(c + QPointF(3.5, 0))

    # --- events ----------------------------------------------------------
    def hoverEnterEvent(self, e):
        self.hover = True
        self.update()

    def hoverLeaveEvent(self, e):
        self.hover = False
        self.update()

    def mousePressEvent(self, e):
        self._press_pos = e.scenePos() if e.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        start, self._press_pos = self._press_pos, None
        scene = self.scene()
        # A click (not a drag) opens the node's settings.
        if (start is not None and scene is not None and hasattr(scene, "node_clicked")
                and (e.scenePos() - start).manhattanLength() < 4):
            scene.node_clicked.emit(self)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            for e in self.edges:
                e.update_path()
            scene = self.scene()
            if scene is not None and hasattr(scene, "moved"):
                scene.moved.emit()
        return super().itemChange(change, value)


class WorkflowScene(QGraphicsScene):
    graph_changed = Signal()
    moved = Signal()                     # a node was dragged (position only)
    node_picker_requested = Signal(object, int)
    node_clicked = Signal(object)        # a node was clicked: show its settings

    def __init__(self):
        super().__init__()
        self.setSceneRect(-4000, -4000, 8000, 8000)
        self._drag: EdgeItem | None = None
        self._rewiring = False
        # Steps from a saved workflow whose integration no longer exists. They are
        # kept untouched so saving does not silently delete them from the file.
        self._orphan_nodes: list[dict] = []
        self._orphan_edges: list[dict] = []

    # --- saving and loading ----------------------------------------------
    @staticmethod
    def _node_dict(n: "NodeItem") -> dict:
        return {"id": n.node_id, "type": n.key, "name": n.name, "subtitle": n.subtitle,
                "trigger": bool(n.trigger), "config": n.config, "x": round(n.pos().x(), 1), "y": round(n.pos().y(), 1)}

    @staticmethod
    def _edge_dict(edge: "EdgeItem") -> dict:
        return {"id": edge.edge_id, "from": edge.src.node.node_id, "port": edge.src.index,
                "to": edge.dst.node.node_id}

    def to_graph(self) -> tuple[list[dict], list[dict]]:
        """The graph as plain dicts for a ``.flow`` file: ``(nodes, edges)``."""
        nodes = sorted(self.nodes(), key=lambda n: (n.pos().x(), n.pos().y(), n.node_id))
        edge_dicts = sorted((self._edge_dict(e) for e in self.edges()),
                            key=lambda e: (e["from"], e["port"], e["to"]))
        return ([self._node_dict(n) for n in nodes] + [dict(n) for n in self._orphan_nodes],
                edge_dicts + [dict(e) for e in self._orphan_edges])

    def park_nodes(self, nodes: list["NodeItem"]) -> None:
        """Remember ``nodes`` (and their links) for the file, then take them off the canvas."""
        ids = {n.node_id for n in nodes}
        for edge in self.edges():
            if edge.src.node.node_id in ids or edge.dst.node.node_id in ids:
                self._orphan_edges.append(self._edge_dict(edge))
        self._orphan_nodes.extend(self._node_dict(n) for n in nodes)

    def load_graph(self, nodes: list[dict], edges: list[dict]) -> int:
        """Rebuild the canvas from ``to_graph`` data. Returns how many steps were kept aside."""
        self._orphan_nodes, self._orphan_edges = [], []
        by_id: dict[str, NodeItem] = {}
        for data in nodes:
            if data["type"] not in CATALOG:
                self._orphan_nodes.append(dict(data))
                continue
            by_id[data["id"]] = self.add_node(
                data["type"], QPointF(float(data.get("x", 0)), float(data.get("y", 0))),
                data.get("name"), data.get("subtitle", ""),
                bool(data["trigger"]) if "trigger" in data else None, node_id=data["id"],
                config=data.get("config"))
        kept = {n["id"] for n in self._orphan_nodes}
        for data in edges:
            source, target = by_id.get(data["from"]), by_id.get(data["to"])
            if source is not None and target is not None:
                edge = self.connect_nodes(source, target, int(data.get("port", 0)))
                if edge is not None and data.get("id"):
                    edge.edge_id = data["id"]
            elif data["from"] in kept or data["to"] in kept:
                self._orphan_edges.append(dict(data))
        return len(self._orphan_nodes)

    # --- graph API -------------------------------------------------------
    def add_node(self, key: str, pos: QPointF, name: str | None = None, subtitle: str = "",
                 trigger: bool | None = None, node_id: str | None = None,
                 config: dict | None = None) -> NodeItem:
        node = NodeItem(key, name, subtitle, trigger, node_id, config)
        node.setPos(pos)
        self.addItem(node)
        self.graph_changed.emit()
        return node

    def connect_nodes(self, a: NodeItem, b: NodeItem, out_index: int = 0) -> EdgeItem | None:
        if a is b or b.in_port is None or not 0 <= out_index < len(a.out_ports):
            return None
        src = a.out_ports[out_index]
        if any(e.src is src and e.dst is b.in_port for e in a.edges):
            return None
        edge = EdgeItem(src, b.in_port)
        a.edges.append(edge)
        b.edges.append(edge)
        self.addItem(edge)
        a.update()
        self.graph_changed.emit()
        return edge

    def rewire_edge(self, edge: EdgeItem, dst: PortItem) -> bool:
        if (edge.scene() is not self or dst.is_output
                or dst.node.in_port is not dst or dst.node.scene() is not self
                or dst.node is edge.src.node):
            return False
        if any(e is not edge and e.src is edge.src and e.dst is dst
               for e in edge.src.node.edges):
            return False
        old_dst = edge.dst
        if old_dst is dst:
            return True
        if old_dst is not None and edge in old_dst.node.edges:
            old_dst.node.edges.remove(edge)
            old_dst.node.update()
        edge.dst = dst
        edge.preview_point = None
        if edge not in dst.node.edges:
            dst.node.edges.append(edge)
        edge.update_path()
        edge.src.node.update()
        dst.node.update()
        self.graph_changed.emit()
        return True

    def nodes(self) -> list[NodeItem]:
        return [i for i in self.items() if isinstance(i, NodeItem)]

    def edges(self) -> list[EdgeItem]:
        return [i for i in self.items() if isinstance(i, EdgeItem) and i.dst]

    def reset_states(self):
        for n in self.nodes():
            n.set_state("idle")
        for e in self.edges():
            e.active = False
            e.update()

    def delete_selected(self):
        selected = list(self.selectedItems())
        nodes = {item for item in selected if isinstance(item, NodeItem)}
        edges = {item for item in selected if isinstance(item, EdgeItem)}
        for node in nodes:
            edges.update(node.edges)
        for edge in edges:
            self._remove_edge(edge)
        for node in nodes:
            self.removeItem(node)
        if nodes or edges:
            self.graph_changed.emit()

    def _remove_edge(self, edge: EdgeItem):
        for port in (edge.src, edge.dst):
            if port and edge in port.node.edges:
                port.node.edges.remove(edge)
                port.node.update()
        if edge.scene() is self:
            self.removeItem(edge)

    def _input_at(self, scene_pos: QPointF) -> PortItem | None:
        for item in self.items(scene_pos):
            if isinstance(item, PortItem) and not item.is_output:
                return item
        return None

    # --- background ------------------------------------------------------
    def drawBackground(self, p: QPainter, rect: QRectF):
        p.fillRect(rect, theme.color("canvas"))
        step = 22
        pen = QPen(theme.color("grid"), 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        x0 = int(rect.left()) - int(rect.left()) % step
        y0 = int(rect.top()) - int(rect.top()) % step
        pts = []
        x = x0
        while x < rect.right():
            y = y0
            while y < rect.bottom():
                pts.append(QPointF(x, y))
                y += step
            x += step
        p.drawPoints(QPolygonF(pts))

    # --- drag from output port to input port -----------------------------
    def _view_transform(self):
        v = self.views()
        return v[0].transform() if v else None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            item = self.itemAt(e.scenePos(), self._view_transform())
            if isinstance(item, PortItem):
                if item.is_output:
                    local_pos = item.mapFromScene(e.scenePos())
                    connected = any(edge.src is item for edge in item.node.edges)
                    plus_start = 24 if not item.label else 58
                    if not connected and local_pos.x() >= plus_start:
                        self.node_picker_requested.emit(item.node, item.index)
                        e.accept()
                        return
                    self._drag = EdgeItem(item)
                    self._rewiring = False
                    self.addItem(self._drag)
                    e.accept()
                    return
                edge = next(
                    (edge for edge in item.node.edges if edge.dst is item), None)
                if edge is not None:
                    self._drag = edge
                    self._rewiring = True
                    edge.preview_point = e.scenePos()
                    edge.update_path()
                    e.accept()
                    return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag:
            if self._rewiring:
                self._drag.preview_point = e.scenePos()
            else:
                self._drag.end_point = e.scenePos()
            self._drag.update_path()
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._drag:
            edge, rewiring = self._drag, self._rewiring
            self._drag, self._rewiring = None, False
            target = self._input_at(e.scenePos())
            if rewiring:
                if target is not None:
                    self.rewire_edge(edge, target)
                edge.preview_point = None
                edge.update_path()
            else:
                self.removeItem(edge)
                if target is not None:
                    self.connect_nodes(edge.src.node, target.node, edge.src.index)
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
        else:
            super().keyPressEvent(e)


class WorkflowView(QGraphicsView):
    resized = Signal()

    def __init__(self, scene: WorkflowScene):
        super().__init__(scene)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self._pan = False
        self._last = QPointF()

    def zoom(self, factor: float):
        s = self.transform().m11() * factor
        if 0.3 <= s <= 2.5:
            self.scale(factor, factor)

    def wheelEvent(self, e):
        self.zoom(1.12 if e.angleDelta().y() > 0 else 1 / 1.12)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton:
            self._pan, self._last = True, e.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._pan:
            d = e.position() - self._last
            self._last = e.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton:
            self._pan = False
            self.unsetCursor()
            return
        super().mouseReleaseEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.resized.emit()

    def fit_graph(self):
        rect = self.scene().itemsBoundingRect()
        if rect.isNull():
            return
        self.resetTransform()
        self.fitInView(rect.adjusted(-60, -60, 60, 60), Qt.AspectRatioMode.KeepAspectRatio)
        if self.transform().m11() > 1.1:
            self.resetTransform()
            self.centerOn(rect.center())
