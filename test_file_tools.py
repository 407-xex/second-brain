import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from llm.file_tools import FileWorkspace
from llm import mathbong_client


class FileToolTests(unittest.TestCase):
    def test_write_read_and_escape(self):
        with tempfile.TemporaryDirectory() as root:
            workspace = FileWorkspace("a" * 32, root)
            workspace.execute("write_file", json.dumps({"path": "demo/main.py", "content": "print(42)"}))
            self.assertEqual(workspace.execute("read_file", '{"path":"demo/main.py"}')["content"], "print(42)")
            for path in ("../outside", "/tmp/outside"):
                with self.assertRaises(ValueError):
                    workspace.path(path)
            (workspace.root / "escape").symlink_to(Path(root))
            with self.assertRaises(ValueError):
                workspace.path("escape/outside")

    def test_tool_result_returned_to_model(self):
        with tempfile.TemporaryDirectory() as root:
            workspace = FileWorkspace("b" * 32, root)
            responses = [
                {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": "write_file",
                     "arguments": json.dumps({"path": "main.py", "content": "print(42)"})}}]}}]},
                {"choices": [{"message": {"role": "assistant", "content": "완료"}}]}]
            def response(*args, **kwargs):
                handle = MagicMock()
                handle.__enter__.return_value.read.return_value = json.dumps(responses.pop(0))
                return handle
            with patch.dict("os.environ", {"MATHBONG_API_KEY": "test"}), \
                    patch.object(mathbong_client, "FileWorkspace", return_value=workspace), \
                    patch.object(mathbong_client, "urlopen", side_effect=response) as send:
                answer = mathbong_client.ask("파일 생성", [], workspace_id="b" * 32)
                self.assertIn(str(workspace.root / "main.py"), answer)
                payload = json.loads(send.call_args.args[0].data)
                self.assertEqual(payload["messages"][-1]["role"], "tool")
                self.assertEqual((workspace.root / "main.py").read_text(), "print(42)")


if __name__ == "__main__":
    unittest.main()
