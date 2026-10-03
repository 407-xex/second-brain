import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import ValidationError

from api.server import AskRequest, _ask_serial
from llm import mathbong_client


class ModelSelectionTests(unittest.TestCase):
    def test_model_validation(self):
        for model in ("", "two models", "x" * 201):
            with self.assertRaises(ValidationError):
                AskRequest(question="question", model=model)
        self.assertEqual(AskRequest(question="question", model="provider/model").model, "provider/model")

    def test_selected_model_reaches_provider_in_both_modes(self):
        store = SimpleNamespace(chunks=[], search=lambda *args: [])
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(vector_store=store)))
        for mode in ("diary", "study"):
            with patch("api.server.get_store", return_value=store), patch.object(
                    mathbong_client, "ask", return_value="answer") as ask:
                result = _ask_serial(AskRequest(question="2026년 9월 29일 일기 요약",
                    mode=mode, model="chosen-model", workspace_id="a" * 32), request)
                self.assertEqual(result.answer, "answer")
                self.assertEqual(ask.call_args.kwargs["model"], "chosen-model")

    def test_provider_payload_uses_explicit_or_shared_default(self):
        with patch.dict(os.environ, {"MATHBONG_API_KEY": "test", "MATHBONG_DEFAULT_MODEL": "shared"}):
            for mode in ("diary", "study"):
                for selected, expected in (("chosen", "chosen"), (None, "shared")):
                    response = io.BytesIO(json.dumps({"choices": [{"message": {"content": "answer"}}]}).encode())
                    with patch.object(mathbong_client, "urlopen", return_value=response) as send:
                        mathbong_client.ask("hello", [], mode=mode, model=selected)
                        self.assertEqual(json.loads(send.call_args.args[0].data)["model"], expected)

    def test_model_catalog(self):
        response = io.BytesIO(b'{"data":[{"id":"b"},{"id":"a"},{"id":"b"},{}]}')
        with patch.dict(os.environ, {"MATHBONG_API_KEY": "test"}), patch.object(
                mathbong_client, "urlopen", return_value=response):
            self.assertEqual(mathbong_client.list_models(), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
