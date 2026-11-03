import io
import json
import unittest
from unittest.mock import patch

from api import server
from llm import mathbong_client
from llm.attachments import prepare_uploads
from pathlib import Path
from tempfile import TemporaryDirectory


class Upload:
    def __init__(self, name, data):
        self.name = name
        self._data = data

    def getvalue(self):
        return self._data


class AttachmentTests(unittest.TestCase):
    def test_oversized_document_is_rejected_without_truncation(self):
        with self.assertRaisesRegex(ValueError, '나누어'):
            prepare_uploads([Upload('long.txt', b'x' * 80001)])

    def test_attachment_request_preserves_history(self):
        body = server.AskRequest(question='continue', images=['data:image/png;base64,AA=='],
                                 history=[{'role': 'user', 'content': 'previous context'}])
        with patch.object(server.mathbong_client, 'ask', return_value='ok') as ask:
            server._ask_serial(body, None)
        self.assertIn('previous context', ask.call_args.args[0])

    def test_build_routes_readable_attachments_to_worker(self):
        body = server.AskRequest(question='implement', conversation_id='a' * 32,
                                 work_mode='build', attachments=[{'name': 'notes', 'text': 'spec'}],
                                 images=['data:image/png;base64,AA=='])
        with TemporaryDirectory() as temp, \
                patch.object(server, '__file__', str(Path(temp) / 'api/server.py')), \
                patch('llm.orchestrator_bridge.dispatch', return_value={
                    'handled': True, 'reply': 'done', 'runs': [{'status': 'success'}]}) as dispatch, \
                patch.object(server.mathbong_client, 'ask') as ask:
            result = server._ask_serial(body, None)
            paths = list((Path(temp) / 'data/attachments').glob('*/*'))
            self.assertEqual(len(paths), 2)
            self.assertTrue(all(str(p) in dispatch.call_args.args[0]['message'] for p in paths))
            self.assertEqual(result.answer, 'done')
            ask.assert_not_called()

    def test_plan_with_attachment_routes_to_project_service(self):
        body = server.AskRequest(question='explain project', conversation_id='a' * 32,
                                 work_mode='plan', attachments=[{'name': 'notes', 'text': 'spec'}])
        with TemporaryDirectory() as temp, \
                patch.object(server, '__file__', str(Path(temp) / 'api/server.py')), \
                patch('llm.orchestrator_bridge.dispatch', return_value={
                    'handled': True, 'reply': 'project plan'}) as dispatch, \
                patch.object(server.mathbong_client, 'ask') as ask:
            self.assertEqual(server._ask_serial(body, None).answer, 'project plan')
            self.assertEqual(len(dispatch.call_args.args[0]['attachment_paths']), 1)
            ask.assert_not_called()

    def test_unhandled_build_does_not_fall_back_to_general_answer(self):
        body = server.AskRequest(question='change', conversation_id='a' * 32,
                                 work_mode='build', attachments=[{'name': 'notes', 'text': 'spec'}])
        with TemporaryDirectory() as temp, \
                patch.object(server, '__file__', str(Path(temp) / 'api/server.py')), \
                patch('llm.orchestrator_bridge.dispatch', return_value={'handled': False}), \
                patch.object(server.mathbong_client, 'ask') as ask:
            with self.assertRaises(server.HTTPException) as error:
                server._ask_serial(body, None)
            self.assertEqual(error.exception.status_code, 409)
            ask.assert_not_called()

    def test_prepare_uploads_separates_images_and_text_documents(self):
        images, documents, names = prepare_uploads([
            Upload("diagram.png", b"png-bytes"), Upload("notes.md", b"# Key point")])
        self.assertEqual(names, ["diagram.png", "notes.md"])
        self.assertTrue(images[0].startswith("data:image/png;base64,"))
        self.assertEqual(documents, [{"name": "notes.md", "text": "# Key point"}])

    def test_api_sends_question_and_attachment_in_one_provider_request(self):
        body = server.AskRequest(question="이 문서를 요약해줘", attachments=[
            {"name": "notes.txt", "text": "중요한 내용"}])
        with patch.object(server.mathbong_client, "ask", return_value="요약") as ask:
            result = server._ask_serial(body, None)
        self.assertEqual(result.answer, "요약")
        self.assertEqual(ask.call_args.args, ("이 문서를 요약해줘", []))
        self.assertEqual(ask.call_args.kwargs["attachments"], [{"name": "notes.txt", "text": "중요한 내용"}])

    def test_provider_payload_contains_document_and_image(self):
        response = {"choices": [{"message": {"content": "답변"}}]}
        handle = io.StringIO(json.dumps(response))
        handle.__enter__ = lambda: handle
        handle.__exit__ = lambda *args: None
        with patch.dict("os.environ", {"MATHBONG_API_KEY": "test"}), \
                patch.object(mathbong_client, "urlopen") as send:
            send.return_value.__enter__.return_value = handle
            mathbong_client.ask("질문", [], images=["data:image/png;base64,AA=="],
                                attachments=[{"name": "memo.txt", "text": "문서 본문"}])
        payload = json.loads(send.call_args.args[0].data)
        content = payload["messages"][1]["content"]
        self.assertEqual(content[0]["type"], "text")
        self.assertIn("[첨부 문서: memo.txt]", content[0]["text"])
        self.assertEqual(content[1]["image_url"]["url"], "data:image/png;base64,AA==")


if __name__ == "__main__":
    unittest.main()
