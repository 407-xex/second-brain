import json
import sqlite3
from contextlib import contextmanager
from uuid import uuid4
from .redaction import redact


class Database:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL,
                    payload TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS projects (
                    name TEXT PRIMARY KEY, path TEXT NOT NULL,
                    status TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, project_name TEXT NOT NULL,
                    status TEXT NOT NULL, spec_path TEXT NOT NULL, result TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            """)
            # Single-worker deployment: interrupted processes must not look like running jobs.
            db.execute("UPDATE runs SET status='interrupted' WHERE status='running'")
            db.execute("UPDATE projects SET status='interrupted' WHERE status='running'")
            columns = {r['name'] for r in db.execute('PRAGMA table_info(projects)')}
            if 'description' not in columns:
                db.execute("ALTER TABLE projects ADD COLUMN description TEXT NOT NULL DEFAULT ''")
            db.execute("CREATE TABLE IF NOT EXISTS project_selection (conversation_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS file_catalog (project_name TEXT, path TEXT, digest TEXT, summary TEXT, PRIMARY KEY(project_name,path))")
            if 'analysis' not in {r['name'] for r in db.execute('PRAGMA table_info(file_catalog)')}:
                db.execute("ALTER TABLE file_catalog ADD COLUMN analysis TEXT NOT NULL DEFAULT '{}'")

    def register(self, name, path):
        with self.connect() as db:
            old = db.execute('SELECT path FROM projects WHERE name=?', (name,)).fetchone()
            if old and old['path'] != str(path):
                raise ValueError('같은 이름에 다른 폴더가 이미 등록되어 있습니다.')
            db.execute("INSERT OR IGNORE INTO projects(name,path,status) VALUES (?,?,'registered')", (name,str(path)))

    def files(self, name):
        with self.connect() as db:
            return [{**dict(r), 'analysis':json.loads(r['analysis'])} for r in db.execute('SELECT path,digest,summary,analysis FROM file_catalog WHERE project_name=? ORDER BY path', (name,))]

    def save_file(self, name, path, digest, summary, analysis=None):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO file_catalog(project_name,path,digest,summary,analysis) VALUES (?,?,?,?,?)',
                       (name,path,digest,redact(summary),json.dumps(redact(analysis or {}),ensure_ascii=False)))

    def selection(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT payload FROM project_selection WHERE conversation_id=?', (identifier,)).fetchone()
            if row:
                return json.loads(row['payload'])
            previous = db.execute("SELECT project_name FROM runs WHERE conversation_id=? AND status='success' ORDER BY created_at DESC,rowid DESC LIMIT 1", (identifier,)).fetchone()
            return {'selected': previous['project_name']} if previous else {}

    def save_selection(self, identifier, state):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO project_selection VALUES (?,?)',
                       (identifier, json.dumps(redact(state), ensure_ascii=False)))

    def describe(self, name, description):
        with self.connect() as db:
            db.execute("UPDATE projects SET description=? WHERE name=? AND description=''",
                       (redact(description), name))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def conversation(self, identifier=None):
        with self.connect() as db:
            if identifier:
                if not db.execute("SELECT 1 FROM conversations WHERE id=?", (identifier,)).fetchone():
                    raise KeyError(identifier)
                return identifier
            identifier = uuid4().hex
            db.execute("INSERT INTO conversations(id) VALUES (?)", (identifier,))
            return identifier

    def add(self, identifier, *messages):
        with self.connect() as db:
            db.executemany("INSERT INTO messages(conversation_id,payload) VALUES (?,?)",
                           [(identifier, json.dumps(redact(m), ensure_ascii=False)) for m in messages])

    def history(self, identifier):
        with self.connect() as db:
            return [json.loads(r["payload"]) for r in db.execute(
                "SELECT payload FROM messages WHERE conversation_id=? ORDER BY id", (identifier,))]

    def projects(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM projects ORDER BY name")]

    def start(self, run_id, conversation, name, path, spec):
        with self.connect() as db:
            db.execute("""INSERT INTO projects(name,path,status) VALUES (?,?,'running')
                ON CONFLICT(name) DO UPDATE SET status='running', updated_at=CURRENT_TIMESTAMP""",
                       (name, str(path)))
            db.execute("INSERT INTO runs(id,conversation_id,project_name,status,spec_path) VALUES (?,?,?,'running',?)",
                       (run_id, conversation, name, str(spec)))

    def finish(self, run_id, name, result):
        result = redact(result)
        with self.connect() as db:
            db.execute("UPDATE runs SET status=?,result=? WHERE id=?",
                       (result["status"], json.dumps(result, ensure_ascii=False), run_id))
            db.execute("UPDATE projects SET status=?,updated_at=CURRENT_TIMESTAMP WHERE name=?",
                       (result["status"], name))

    def run(self, run_id):
        with self.connect() as db:
            row = db.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result['result'] = json.loads(result['result']) if result['result'] else None
        return result
