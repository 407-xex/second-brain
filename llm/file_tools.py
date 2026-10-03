"""File tools scoped to one conversation's generated project."""

import json
import re
from pathlib import Path

TOOLS = [{"type": "function", "function": {
    "name": name, "description": description,
    "parameters": {"type": "object", "properties": properties,
                   "required": required, "additionalProperties": False}}}
    for name, description, properties, required in [
        ("write_file", "Create or replace a UTF-8 file in this project's directory.",
         {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
        ("read_file", "Read a UTF-8 file in this project.",
         {"path": {"type": "string"}}, ["path"]),
        ("list_files", "List files in this project.", {}, []),
    ]]


class FileWorkspace:
    def __init__(self, identifier, root=None):
        if not re.fullmatch(r"[a-f0-9]{32}", identifier):
            raise ValueError("올바른 대화 ID가 필요합니다.")
        base = root or Path.home() / "Desktop" / "SecondBrain"
        self.root = Path(base) / identifier
        if self.root.is_symlink():
            raise ValueError("작업 폴더가 심볼릭 링크입니다.")
        self.root.mkdir(parents=True, exist_ok=True)
        self.root = self.root.resolve()
        self.written = []

    def path(self, value):
        if not isinstance(value, str) or not value or Path(value).is_absolute():
            raise ValueError("작업 폴더 안의 상대 경로를 사용하세요.")
        path = self.root / value
        if any(part in ("..", ".git") for part in Path(value).parts):
            raise ValueError("허용되지 않은 경로입니다.")
        if path.is_symlink() or not path.resolve().is_relative_to(self.root):
            raise ValueError("작업 폴더 밖에는 접근할 수 없습니다.")
        return path

    def execute(self, name, arguments):
        args = json.loads(arguments)
        if name == "list_files":
            return {"files": [p.relative_to(self.root).as_posix() for p in self.root.rglob("*")
                              if p.is_file() and not p.is_symlink()][:500]}
        path = self.path(args["path"])
        if name == "write_file":
            content = args["content"]
            if not isinstance(content, str) or len(content.encode()) > 1_000_000:
                raise ValueError("파일 내용은 1MB 이하의 문자열이어야 합니다.")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            self.written.append(str(path))
            return {"written": str(path), "bytes": path.stat().st_size}
        if name == "read_file":
            if path.stat().st_size > 1_000_000:
                raise ValueError("읽을 파일이 너무 큽니다.")
            return {"content": path.read_text(encoding="utf-8")}
        raise ValueError("지원하지 않는 도구입니다.")
