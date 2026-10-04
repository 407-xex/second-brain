import asyncio
import io
import tempfile
import unittest
from pathlib import Path

from app.database import Database
from app.redaction import redact, write_redacted


class RedactionTests(unittest.TestCase):
    def test_nested_and_database(self):
        secret = "sk-" + "testcredential123456"
        payload = {"content": secret, "nested": [{"header": "Bearer " + "abcdef0123456789"}]}
        self.assertNotIn(secret, str(redact(payload)))
        self.assertNotIn("abcdef0123456789", str(redact(payload)))
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "test.sqlite3")
            cid = db.conversation()
            db.add(cid, payload)
            self.assertNotIn(secret, str(db.history(cid)))

    def test_split_secret_never_written(self):
        async def check():
            stream = asyncio.StreamReader()
            log = io.StringIO()
            task = asyncio.create_task(write_redacted(stream, log))
            stream.feed_data(b"prefix sk-test")
            await asyncio.sleep(0)
            self.assertEqual(log.getvalue(), "")
            stream.feed_data(b"credential123456\nBearer abcdef0123456789")
            stream.feed_eof()
            await task
            self.assertEqual(log.getvalue(), "prefix [REDACTED]\n[REDACTED]")
        asyncio.run(check())
