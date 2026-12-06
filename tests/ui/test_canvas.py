import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtWidgets import QApplication, QGraphicsSceneMouseEvent

from app.ui.canvas import WorkflowScene, WorkflowView


class WorkflowConnectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.scene = WorkflowScene()
        self.view = WorkflowView(self.scene)
        self.view.show()
        self.application.processEvents()
        self.addCleanup(self.view.close)

    def test_selected_connection_can_be_deleted(self):
        source = self.scene.add_node("manual", QPointF(0, 0))
        target = self.scene.add_node("ai_agent", QPointF(190, 0))
        edge = self.scene.connect_nodes(source, target)

        edge.setSelected(True)
        self.scene.delete_selected()

        self.assertEqual(self.scene.edges(), [])
        self.assertNotIn(edge, source.edges)
        self.assertNotIn(edge, target.edges)
        self.assertIn(source, self.scene.nodes())
        self.assertIn(target, self.scene.nodes())

    def test_connection_can_be_rewired_to_another_input(self):
        source = self.scene.add_node("manual", QPointF(0, 0))
        old_target = self.scene.add_node("ai_agent", QPointF(190, 0))
        new_target = self.scene.add_node("teams", QPointF(380, 0))
        edge = self.scene.connect_nodes(source, old_target)

        self.assertTrue(self.scene.rewire_edge(edge, new_target.in_port))

        self.assertIs(edge.dst, new_target.in_port)
        self.assertNotIn(edge, old_target.edges)
        self.assertIn(edge, new_target.edges)
        self.assertEqual(self.scene.edges(), [edge])

    def test_clicking_an_empty_output_plus_requests_node_picker(self):
        source = self.scene.add_node("manual", QPointF(0, 0))
        requested = []
        self.scene.node_picker_requested.connect(
            lambda node, index: requested.append((node, index)))
        event = QGraphicsSceneMouseEvent(QEvent.Type.GraphicsSceneMousePress)
        event.setScenePos(QPointF(110, 38))
        event.setButton(Qt.MouseButton.LeftButton)
        event.setButtons(Qt.MouseButton.LeftButton)

        self.scene.mousePressEvent(event)

        self.assertEqual(requested, [(source, 0)])


if __name__ == "__main__":
    unittest.main()
