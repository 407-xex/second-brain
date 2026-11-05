import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
from openai.types.chat import ChatCompletionMessage

from app.config import Settings
from app.database import Database
from app.main import create_app
from app.runner import Runner


def response(content=None, calls=None):
    return SimpleNamespace(choices=[SimpleNamespace(message=ChatCompletionMessage(
        role="assistant", content=content, tool_calls=calls))])


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.settings = Settings("test", "test-model", self.root / "data/db.sqlite", self.root / "projects")

    def tearDown(self):
        self.temp.cleanup()

    def test_chat_and_history_and_unknown_id(self):
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=AsyncMock(return_value=response("안녕하세요")))))
        with TestClient(create_app(self.settings, client)) as api:
            result = api.post("/chat", json={"message": "안녕"}).json()
            self.assertEqual(result["runs"], [])
            identifier = result["conversation_id"]
            api.post("/chat", json={"message": "이어서", "conversation_id": identifier})
            self.assertEqual(len(api.app.state.service.database.history(identifier)), 4)
            self.assertEqual(api.post("/chat", json={"message": " "}).status_code, 422)
            self.assertEqual(api.post("/chat", json={"message": "x", "conversation_id": "f" * 32}).status_code, 404)

    def test_tool_result_is_sent_back_to_openai(self):
        calls = [{"id": "call_1", "type": "function", "function": {
            "name": "run_opencode", "arguments": json.dumps({"project_name": "demo", "spec": "Build a script"})}}]
        create = AsyncMock(side_effect=[response(calls=calls), response("완료했습니다")])
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        with TestClient(create_app(self.settings, client)) as api:
            api.app.state.service.runner.run = AsyncMock(return_value={"status": "success", "output": "tests passed"})
            api.app.state.service.selection.choose = AsyncMock(return_value=({'project_name': 'demo', 'spec': 'Build a script', '_description': None}, None))
            result = api.post("/chat", json={"message": "만들어줘"}).json()
            self.assertEqual(result["reply"], "완료했습니다")
            sent = create.call_args.kwargs
            self.assertEqual(sent["tool_choice"], "none")
            self.assertIn("tests passed", sent["messages"][-1]["content"])

    def test_select_folder_uses_finder_picker(self):
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=AsyncMock(return_value=response("안녕하세요")))))
        chosen = self.root / "chosen-project"
        chosen.mkdir()
        picker = SimpleNamespace(choose=AsyncMock(return_value=chosen))
        with TestClient(create_app(self.settings, client, picker)) as api:
            api.app.state.catalog.select = AsyncMock(return_value={"analyzed": 2, "skipped": 1, "files": []})
            result = api.post("/projects/select-folder")
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["analyzed"], 2)
            api.app.state.catalog.select.assert_awaited_once_with(chosen)

    def test_select_folder_handles_cancellation(self):
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=AsyncMock(return_value=response("안녕하세요")))))
        picker = SimpleNamespace(choose=AsyncMock(return_value=None))
        with TestClient(create_app(self.settings, client, picker)) as api:
            result = api.post("/projects/select-folder", json={"project_name": "demo"})
            self.assertEqual(result.status_code, 409)
            self.assertIn("취소", result.json()["detail"])

    def test_approval_invalidation_and_decline_routes(self):
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=AsyncMock(return_value=response("안녕하세요")))))
        with TestClient(create_app(self.settings, client)) as api:
            conversation_id = "a" * 32
            first = api.app.state.workflow.save_plan_approval(conversation_id, {"spec": "first"})
            second = api.app.state.workflow.save_plan_approval(conversation_id, {"spec": "second"})

            declined = api.post(f"/conversation/{conversation_id}/approvals/decline",
                                json={"approval_id": first})
            self.assertEqual(declined.status_code, 200)
            self.assertEqual(declined.json(), {"declined": True})
            self.assertIsNone(api.app.state.workflow.take_plan_approval(conversation_id, first))

            invalidated = api.post(f"/conversation/{conversation_id}/approvals/invalidate")
            self.assertEqual(invalidated.status_code, 200)
            self.assertEqual(invalidated.json(), {"invalidated": 1})
            self.assertIsNone(api.app.state.workflow.take_plan_approval(conversation_id, second))

    def test_real_subprocess_reuses_folder_and_handles_errors(self):
        async def run():
            from dataclasses import replace
            db = Database(self.settings.database)
            cid = db.conversation()
            binary = self.root / "fake-opencode"
            binary.write_text(f"#!{sys.executable}\n" + """from pathlib import Path
import argparse
parser = argparse.ArgumentParser()
parser.add_argument('command', choices=['run'])
parser.add_argument('message')
parser.add_argument('--model')
parser.add_argument('--format', choices=['json'], required=True)
parser.add_argument('--file', required=True)
args = parser.parse_args()
assert args.message
assert Path(args.file).is_absolute()
p = Path('count.txt')
p.write_text(str(int(p.read_text())+1) if p.exists() else '1')
print(Path(args.file).read_text())
""")
            binary.chmod(0o700)
            runner = Runner(replace(self.settings, binary=str(binary)), db)
            # Exercise the subprocess primitive; public run is covered by fail-closed gate tests.
            self.assertEqual((await runner._run(cid, "demo", "first"))["status"], "success")
            self.assertEqual((await runner._run(cid, "demo", "second"))["status"], "success")
            self.assertEqual((self.settings.projects / "demo/count.txt").read_text(), "2")
            self.assertEqual(len(db.projects()), 1)
            self.assertEqual((await runner.run(cid, "../bad", "x"))["status"], "error")
            missing = Runner(replace(self.settings, binary=str(self.root / "missing")), db)
            self.assertEqual((await missing._run(cid, "demo", "x"))["status"], "not_installed")
            binary.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(10)\n")
            slow = Runner(replace(self.settings, binary=str(binary), code_timeout=.05), db)
            self.assertEqual((await slow._run(cid, "demo", "x"))["status"], "timeout")
            binary.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(2)\n")
            self.assertEqual((await runner._run(cid, "demo", "x"))["returncode"], 2)
        asyncio.run(run())
