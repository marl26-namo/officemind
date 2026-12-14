"""Saved chats: a chat is kept in the project and opens again after a restart."""
import tempfile
import unittest
from pathlib import Path

from app.services.chat_store import ChatStore, title_from
from app.services.workspace import Workspace

PASSWORD = "correct horse battery"


class ChatStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = Workspace.create(Path(self.tmp.name), "FDH", PASSWORD)

    def test_a_chat_is_saved_with_its_messages(self):
        store = ChatStore(self.workspace)
        chat = store.create(mode="workflow")
        store.append(chat["id"], "user", "Create a secretary workflow")
        store.append(chat["id"], "assistant", "Workflow ready: 4 steps.")

        again = ChatStore(self.workspace)        # a fresh start reads the same file
        saved = again.get(chat["id"])
        self.assertEqual(saved["mode"], "workflow")
        self.assertEqual(saved["title"], "Create a secretary workflow")
        self.assertEqual([m["who"] for m in saved["messages"]], ["user", "assistant"])

    def test_new_chats_are_listed_newest_first(self):
        store = ChatStore(self.workspace)
        first = store.create()
        store.append(first["id"], "user", "First chat")
        second = store.create()
        store.append(second["id"], "user", "Second chat")
        titles = [chat["title"] for chat in store.list()]
        self.assertEqual(titles, ["Second chat", "First chat"])

    def test_an_empty_chat_has_no_title_from_nothing(self):
        store = ChatStore(self.workspace)
        chat = store.create()
        self.assertEqual(store.get(chat["id"])["title"], "New chat")
        store.append(chat["id"], "user", "   ")
        self.assertEqual(store.get(chat["id"])["title"], "New chat")

    def test_a_long_title_is_shortened(self):
        text = "a" * 100
        self.assertEqual(len(title_from(text)), 49)
        self.assertTrue(title_from(text).endswith("…"))

    def test_a_chat_can_be_deleted(self):
        store = ChatStore(self.workspace)
        chat = store.create()
        store.append(chat["id"], "user", "Something")
        store.delete(chat["id"])
        self.assertEqual(store.list(), [])
        self.assertIsNone(store.get(chat["id"]))

    def test_a_project_with_no_folder_keeps_chats_in_memory(self):
        store = ChatStore(None)
        chat = store.create()
        store.append(chat["id"], "user", "Hello")
        self.assertEqual(len(store.list()), 1)


if __name__ == "__main__":
    unittest.main()
