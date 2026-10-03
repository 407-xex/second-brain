"""Local, transaction-safe conversation persistence."""

import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data/conversations.sqlite3"


class Conversations:
    def __init__(self, path=DB_PATH):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, mode TEXT, title TEXT, messages TEXT, updated TEXT)")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, mode, messages=()):
        identifier = uuid.uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO conversations VALUES (?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%f','now'))",
                       (identifier, mode, "새 대화", "[]"))
        if messages:
            self.save(identifier, list(messages))
        return identifier

    def list(self, mode):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,title,updated FROM conversations WHERE mode=? ORDER BY updated DESC", (mode,))]

    def load(self, identifier):
        with self.connect() as db:
            row = db.execute("SELECT * FROM conversations WHERE id=?", (identifier,)).fetchone()
        if row is None:
            return None
        return {**dict(row), "messages": json.loads(row["messages"])}

    def save(self, identifier, messages):
        title = next((m["content"].strip()[:40] for m in messages if m["role"] == "user"), "새 대화")
        with self.connect() as db:
            result = db.execute("UPDATE conversations SET title=?, messages=?, updated=strftime('%Y-%m-%dT%H:%M:%f','now') WHERE id=?",
                                (title, json.dumps(messages, ensure_ascii=False), identifier))
            if not result.rowcount:
                raise ValueError("삭제된 대화입니다. 새 대화를 시작해 주세요.")

    def delete(self, identifier):
        with self.connect() as db:
            db.execute("DELETE FROM conversations WHERE id=?", (identifier,))
