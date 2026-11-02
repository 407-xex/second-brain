import tempfile
import unittest
from pathlib import Path
from threading import Event

from dashboard.conversations import Conversations
from dashboard.request_queue import RequestQueue


class RequestQueueTests(unittest.TestCase):
    def test_cancelled_reply_cannot_overwrite_new_request(self):
        with tempfile.TemporaryDirectory() as directory:
            conversations = Conversations(Path(directory) / 'chat.db')
            identifier = conversations.create('study')
            release = Event()
            queue = RequestQueue()
            def slow():
                release.wait(5)
                return {'role':'assistant','content':'old'}
            old = queue.submit(conversations, identifier, [], slow)
            try:
                self.assertTrue(queue.cancel())
                new = queue.submit(conversations, identifier, [], lambda: {'role':'assistant','content':'new'})
                new.result(timeout=2)
                release.set()
                if not old.cancelled():
                    old.result(timeout=2)
                self.assertEqual(conversations.load(identifier)['messages'][-1]['content'], 'new')
            finally:
                release.set()
                queue.executor.shutdown(wait=True)

    def test_background_answer_stays_with_original_conversation(self):
        with tempfile.TemporaryDirectory() as directory:
            conversations = Conversations(Path(directory) / "chat.db")
            original = conversations.create("study")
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
