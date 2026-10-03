import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dashboard.conversations import Conversations
from api import server


class ConversationTests(unittest.TestCase):
    def test_clock_question_does_not_require_diary(self):
        now = datetime(2026, 10, 2, 0, 37, tzinfo=timezone(timedelta(hours=9)))
        for question in ("오늘 몇월 며칠이야?", "지금 몇 시야?", "오늘 날짜 알려줘"):
            with patch.object(server, "local_now", return_value=now), \
                    patch.object(server, "analyze") as analyze:
                result = server._ask_serial(server.AskRequest(question=question), None)
                self.assertIn("2026년 10월 02일", result.answer)
                self.assertIn("00시 37분", result.answer)
                analyze.assert_not_called()

    def test_today_changes_at_midnight_despite_history(self):
        from llm.date_intent import analyze
        tz = timezone(timedelta(hours=9))
        for day in (1, 2):
            now = datetime(2026, 10, day, 0, 0, tzinfo=tz)
            store = SimpleNamespace(chunks=[], search=lambda *args: [])
            request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(vector_store=store)))
            body = server.AskRequest(question="오늘 일기 요약해줘", history=[
                {"role": "user", "content": "2025년 9월 3일의 일기를 알려줘"}])
            with patch.object(server, "local_now", return_value=now), \
                    patch.object(server, "analyze", wraps=analyze) as parser:
                response = server._ask_serial(body, request)
                self.assertIn(now.date().isoformat(), response.answer)
                self.assertEqual(parser.call_args.args[0], body.question)

    def test_persistence_isolation_and_deletion(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "conversations.db"
            store = Conversations(path)
            first = store.create("diary")
            other = store.create("study")
            messages = [{"role": "user", "content": "지난 목표는?"},
                        {"role": "assistant", "content": "답변", "sources": [{"node_id": "x"}]}]
            store.save(first, messages)
            reopened = Conversations(path)
            self.assertEqual(reopened.load(first)["messages"], messages)
            self.assertEqual([c["id"] for c in reopened.list("study")], [other])
            reopened.delete(first)
            self.assertIsNone(reopened.load(first))
            with self.assertRaises(ValueError):
                store.save(first, messages)
            self.assertIsNotNone(reopened.load(other))

    def test_history_reaches_retrieval_and_answer(self):
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            vector_store=SimpleNamespace(chunks=[], search=lambda *args: [
                {"metadata": {"file": "a"}, "text": "test", "score": .9}]))))
        intent = SimpleNamespace(clarification=None, start_date=None, end_date=None, query="목표")
        body = server.AskRequest(question="그건 어떻게 됐어?", history=[
            {"role": "user", "content": "지난 달 운동 목표"}])
        with patch.object(server, "analyze", return_value=intent) as analyze, \
                patch.object(server.mathbong_client, "ask", return_value="answer") as ask:
            server._ask_serial(body, request)
            self.assertIn("지난 달 운동 목표", analyze.call_args.args[0])
            self.assertIn("그건 어떻게 됐어?", ask.call_args.args[0])
            self.assertIn("지난 달 운동 목표", ask.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
