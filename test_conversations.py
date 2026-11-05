import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dashboard.conversations import Conversations, set_approval_outcome
from api import server


class ConversationTests(unittest.TestCase):
    def test_clock_question_does_not_require_store(self):
        now = datetime(2026, 10, 2, 0, 37, tzinfo=timezone(timedelta(hours=9)))
        for question in ("오늘 몇월 며칠이야?", "지금 몇 시야?", "오늘 날짜 알려줘"):
            with patch.object(server, "local_now", return_value=now), \
                    patch.object(server, "get_store") as get_store:
                result = server._ask_serial(server.AskRequest(question=question), None)
                self.assertIn("2026년 10월 02일", result.answer)
                self.assertIn("00시 37분", result.answer)
                get_store.assert_not_called()

    def test_persistence_isolation_and_deletion(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "conversations.db"
            store = Conversations(path)
            first = store.create("study")
            other = store.create("study")
            messages = [{"role": "user", "content": "지난 목표는?"},
                        {"role": "assistant", "content": "답변", "sources": [{"node_id": "x"}]}]
            store.save(first, messages)
            reopened = Conversations(path)
            self.assertEqual(reopened.load(first)["messages"], messages)
            self.assertEqual({c["id"] for c in reopened.list("study")}, {first, other})
            reopened.delete(first)
            self.assertIsNone(reopened.load(first))
            with self.assertRaises(ValueError):
                store.save(first, messages)
            self.assertIsNotNone(reopened.load(other))

    def test_history_reaches_retrieval_and_answer(self):
        store = SimpleNamespace(search=lambda *args: [
            {"metadata": {"file": "a"}, "text": "test", "score": .9}])
        body = server.AskRequest(question="그건 어떻게 됐어?", history=[
            {"role": "user", "content": "지난 달 학습 목표"}])
        with patch.object(server, "get_store", return_value=store), \
                patch.object(server.mathbong_client, "ask", return_value="answer") as ask:
            server._ask_serial(body, None)
            self.assertIn("그건 어떻게 됐어?", ask.call_args.args[0])
            self.assertIn("지난 달 학습 목표", ask.call_args.args[0])

    def test_approval_outcome_persists_on_its_answer_card(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Conversations(Path(directory) / 'conversations.db')
            conversation_id = store.create('study')
            messages = [{"role": "assistant", "content": "계획", "approval": {"id": "a" * 32}}]

            self.assertTrue(set_approval_outcome(messages, 'a' * 32, 'declined'))
            store.save(conversation_id, messages)

            saved = store.load(conversation_id)['messages'][0]
            self.assertEqual(saved['approval_outcome'], 'declined')
            self.assertFalse(set_approval_outcome(messages, 'b' * 32, 'allowed'))


if __name__ == "__main__":
    unittest.main()
