import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import datetime

from llm.date_intent import analyze
from storage.key_concepts import extract_concepts


class DateIntentTests(unittest.TestCase):
    def test_person_question_does_not_ask_for_identity_clarification(self):
        with patch("llm.date_intent.analyze_json") as api:
            intent = analyze("가상인물에 대해서 알려줘", datetime(2026, 10, 3), [])
        api.assert_not_called()
        self.assertIsNone(intent.clarification)

    def test_rules(self):
        now = datetime(2026, 10, 3)
        for question, start, end in [
            ("2026년 10월 2일 기록", "2026-10-02", "2026-10-02"),
            ("2026-09-01부터 2026-09-30까지", "2026-09-01", "2026-09-30"),
            ("어제 일기", "2026-10-02", "2026-10-02"),
            ("지난주 기록", "2026-09-21", "2026-09-27"),
            ("지난달 기록", "2026-09-01", "2026-09-30"),
        ]:
            with self.subTest(question=question):
                intent = analyze(question, now, [])
                self.assertEqual(intent.start_date.isoformat() if intent.start_date else None, start)
                self.assertEqual(intent.end_date.isoformat() if intent.end_date else None, end)
                self.assertEqual(intent.query, question)

    def test_invalid_and_ambiguous_dates(self):
        now = datetime(2026, 10, 3)
        self.assertIsNotNone(analyze("2026-02-30 기록", now, []).clarification)
        self.assertIsNotNone(analyze("9월 기록", now, ["2025-09-01", "2026-09-01"]).clarification)

    def test_graph_keywords_are_grounded(self):
        text = "민수와 로봇 프로젝트를 준비했다."
        with tempfile.TemporaryDirectory() as directory, patch("storage.key_concepts.CACHE", Path(directory)), patch(
                "storage.key_concepts.analyze_json", return_value={"concepts": [
                    {"label": "민수", "category": "인물", "evidence": text},
                    {"label": "허구", "category": "주제", "evidence": "없는 문장"}]} ) as analyze:
            concepts = extract_concepts(text)
            self.assertEqual(extract_concepts(text), concepts)
            analyze.assert_called_once()
        self.assertIn("민수", [item["label"] for item in concepts])
        self.assertEqual(len(concepts), 1)
        self.assertTrue(all(item["evidence"] in text for item in concepts))

    def test_ambiguous_query_uses_mathbong_with_selected_model(self):
        with patch("llm.date_intent.analyze_json", return_value={"query": "민수"}) as analyze_api:
            intent = analyze("최근 민수에 대해 알려줘", datetime(2026, 10, 3), [], model="chosen")
        self.assertEqual(intent.query, "민수")
        self.assertEqual(analyze_api.call_args.kwargs["model"], "chosen")


if __name__ == "__main__":
    unittest.main()
