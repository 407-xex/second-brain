"""Local, transaction-safe conversation persistence."""

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data/conversations.sqlite3"


def conversation_title(question):
    """Compact topic + intent title derived only from the opening question."""
    text = re.sub(r'\s+', ' ', question).strip()
    if not text:
        return '새 대화'
    intents = [
        (r'요약|정리', '요약'), (r'비교|차이', '비교'),
        (r'디버깅|오류|에러|버그', '문제 해결'), (r'테스트|검증', '테스트'),
        (r'실행|켜줘|띄워', '실행'), (r'수정|변경|고쳐|개선', '수정'),
        (r'추가', '기능 추가'), (r'만들|제작|구현', '제작'),
        (r'설명|알려|뭐야|무엇|어떤|왜|어떻게', '설명'),
    ]
    intent = next((label for pattern, label in intents if re.search(pattern, text)), '')
    topic = re.split(r'(?:에\s*대해서|에\s*대해|에\s*관해서|에\s*관해)', text, maxsplit=1)[0]
    topic = re.sub(r'^(?:혹시|우선|일단|좀)\s+', '', topic)
    topic = re.sub(r'\s*(?:요약|정리|비교|설명|실행|수정|변경|추가|제작|구현|테스트|검증)?\s*'
                   r'(?:해\s*줘|해주세요|해\s*주세요|시켜\s*봐|시켜\s*줘|알려\s*줘|알려주세요|해봐)[.!?。]*$', '', topic).strip()
    topic = re.sub(r'[?!。]+$', '', topic).strip()
    if intent and topic.endswith(intent):
        topic = topic[:-len(intent)].strip()
    suffix = ' '+intent if intent else ''
    topic = topic or text
    return topic[:40-len(suffix)].rstrip()+suffix


def set_approval_outcome(messages, approval_id, outcome):
    """Store a user's decision on the assistant card that requested approval."""
    for message in messages:
        approval = message.get('approval')
        if isinstance(approval, dict) and approval.get('id') == approval_id:
            message['approval_outcome'] = outcome
            return True
    return False


class Conversations:
    def __init__(self, path=DB_PATH):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, mode TEXT, title TEXT, messages TEXT, updated TEXT)")
            db.execute('CREATE TABLE IF NOT EXISTS graph_activity (conversation_id TEXT PRIMARY KEY, request_id TEXT, phase TEXT, sources TEXT)')

    def graph_update(self, identifier, request_id, phase, sources=()):
        with self.connect() as db:
            if phase == 'searching':
                db.execute('INSERT OR REPLACE INTO graph_activity VALUES (?,?,?,?)',
                           (identifier, request_id, phase, json.dumps(list(sources))))
            else:
                db.execute('UPDATE graph_activity SET phase=?,sources=? WHERE conversation_id=? AND request_id=?',
                           (phase, json.dumps(list(sources)), identifier, request_id))

    def graph_state(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT * FROM graph_activity WHERE conversation_id=?', (identifier,)).fetchone()
        return {**dict(row), 'sources':json.loads(row['sources'])} if row else None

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
        title = next((conversation_title(m["content"]) for m in messages if m["role"] == "user"), "새 대화")
        with self.connect() as db:
            result = db.execute("UPDATE conversations SET title=?, messages=?, updated=strftime('%Y-%m-%dT%H:%M:%f','now') WHERE id=?",
                                (title, json.dumps(messages, ensure_ascii=False), identifier))
            if not result.rowcount:
                raise ValueError("삭제된 대화입니다. 새 대화를 시작해 주세요.")

    def delete(self, identifier):
        with self.connect() as db:
            db.execute("DELETE FROM conversations WHERE id=?", (identifier,))
            db.execute('DELETE FROM graph_activity WHERE conversation_id=?', (identifier,))
