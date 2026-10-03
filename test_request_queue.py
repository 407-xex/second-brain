import tempfile
import unittest
from pathlib import Path
from threading import Event

from dashboard.conversations import Conversations
from dashboard.request_queue import RequestQueue


class RequestQueueTests(unittest.TestCase):
    def test_background_answer_stays_with_original_conversation(self):
        with tempfile.TemporaryDirectory() as directory:
            conversations = Conversations(Path(directory) / "chat.db")
            original = conversations.create("diary")
            other = conversations.create("study")
            messages = [{"role": "user", "content": "question"}]
            conversations.save(original, messages)
            release = Event()
            queue = RequestQueue()
            def request():
                release.wait(5)
                return {"role": "assistant", "content": "answer", "sources": [{"node_id": "x"}]}
            try:
                future = queue.submit(conversations, original, messages, request)
                self.assertEqual(conversations.load(other)["messages"], [])
                release.set()
                future.result(timeout=5)
                self.assertEqual(conversations.load(original)["messages"][-1]["sources"], [{"node_id": "x"}])
                self.assertEqual(conversations.load(other)["messages"], [])
            finally:
                release.set()
                queue.executor.shutdown(wait=True)
