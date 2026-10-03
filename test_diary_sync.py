import json
import tempfile
import unittest
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from watcher.diary_sync import DiarySync


class DiarySyncTests(unittest.TestCase):
    def test_add_edit_delete_and_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "diary"
            root.mkdir()
            model = Mock()
            model.encode.side_effect = lambda texts, **kw: np.array([[1., 2.] for _ in texts])
            store = SimpleNamespace(chunks=[], vectors=np.empty((0, 2)), model=model,
                                    _lock=Lock(), data_path=Path(directory) / "index.json")
            invalidate = Mock()
            sync = DiarySync(store, root, Lock(), invalidate)
            diary = root / "2026-10-02.md"
            diary.write_text("새로운 일기", encoding="utf-8")
            sync.sync()
            self.assertEqual(store.chunks[0]["date"], "2026-10-02")
            self.assertEqual(store.chunks[0]["text"], "새로운 일기")
            sync.sync()
            self.assertEqual(model.encode.call_count, 1)
            diary.write_text("수정된 일기", encoding="utf-8")
            sync.sync()
            self.assertEqual(store.chunks[0]["text"], "수정된 일기")
            self.assertEqual(json.loads(store.data_path.read_text())[0]["text"], "수정된 일기")
            diary.rename(root / "2026-10-03.md")
            sync.sync()
            self.assertEqual(store.chunks[0]["date"], "2026-10-03")
            (root / "2026-10-03.md").unlink()
            sync.sync()
            self.assertEqual(store.chunks, [])
            self.assertEqual(store.vectors.shape, (0, 2))
            self.assertEqual(invalidate.call_count, 4)

    def test_missing_folder_preserves_index(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SimpleNamespace(chunks=[{"text": "keep"}])
            sync = DiarySync(store, Path(directory) / "missing", Lock(), Mock())
            with self.assertRaises(ValueError):
                sync.sync()
            self.assertEqual(store.chunks, [{"text": "keep"}])


if __name__ == "__main__":
    unittest.main()
