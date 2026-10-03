"""Incrementally synchronize the local vault with the live JSON vector index."""

import hashlib
import json
import logging
import os
from pathlib import Path
from threading import Event, Thread

import numpy as np

from chunk_diary import chunk_diary
from llm.current_time import local_now
from storage.keywords import extract_keywords, file_keywords

logger = logging.getLogger(__name__)


class DiarySync:
    def __init__(self, store, root, request_lock, invalidate):
        self.store = store
        self.root = Path(root).expanduser().resolve()
        self.request_lock = request_lock
        self.invalidate = invalidate
        self.stop_event = Event()
        self.status = {"state": "starting", "updated_files": 0, "last_checked": None}
        self.thread = Thread(target=self.run, daemon=True, name="diary-sync")

    def sync(self):
        if not self.root.is_dir():
            raise ValueError("일기 폴더를 찾을 수 없습니다.")
        files = {}
        def walk_error(error):
            raise error
        for directory, dirs, names in os.walk(self.root, onerror=walk_error, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(names):
                path = Path(directory) / name
                if path.suffix.lower() != ".md" or name.startswith(".") or path.is_symlink():
                    continue
                before = path.stat()
                text = path.read_text(encoding="utf-8")
                after = path.stat()
                if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
                    return
                files[path.relative_to(self.root).as_posix()] = (text, hashlib.sha256(text.encode()).hexdigest())
        with self.request_lock:
            existing = {}
            for chunk in self.store.chunks:
                existing.setdefault(chunk.get("file"), []).append(chunk)
            updated = 0
            result = []
            for filename, (text, digest) in files.items():
                previous = existing.get(filename, [])
                if previous and all(c.get("source_hash") == digest for c in previous):
                    result.extend(previous)
                    continue
                chunks = chunk_diary(filename, text) if text.strip() else []
                keywords = file_keywords(filename, chunks)
                reusable = {c["text"]: c["embedding"] for c in previous}
                missing = [c for c in chunks if c["text"] not in reusable]
                if missing:
                    with self.store._lock:
                        vectors = self.store.model.encode([c["text"] for c in missing],
                            convert_to_numpy=True, show_progress_bar=False, batch_size=16)
                    reusable.update({c["text"]: v.tolist() for c, v in zip(missing, vectors)})
                for chunk in chunks:
                    chunk.update(embedding=reusable[chunk["text"]], source_hash=digest,
                                 keywords=extract_keywords(chunk["text"]), file_keywords=keywords)
                result.extend(chunks)
                updated += 1
            removed = len(set(existing) - set(files))
            if result != self.store.chunks:
                dimension = self.store.vectors.shape[1]
                vectors = np.asarray([c["embedding"] for c in result], dtype=np.float32).reshape(-1, dimension)
                norms = np.linalg.norm(vectors, axis=1, keepdims=True)
                if not np.isfinite(vectors).all() or np.any(norms == 0):
                    raise ValueError("새 임베딩 값이 올바르지 않습니다.")
                destination = self.store.data_path
                temporary = destination.with_suffix(".sync.tmp")
                try:
                    with temporary.open("w", encoding="utf-8") as handle:
                        json.dump(result, handle, ensure_ascii=False)
                        handle.flush()
                        os.fsync(handle.fileno())
                    temporary.replace(destination)
                finally:
                    temporary.unlink(missing_ok=True)
                self.store.chunks = result
                self.store.vectors = vectors / norms
                if hasattr(self.store, "refresh_file_index"):
                    self.store.refresh_file_index()
                self.invalidate()
            self.status = {"state": "ready", "updated_files": updated, "removed_files": removed,
                           "files": len(files), "chunks": len(result),
                           "last_checked": local_now().isoformat()}

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.sync()
            except Exception:
                logger.exception("일기 자동 동기화 실패")
                self.status = {**self.status, "state": "error", "error": "일기 폴더 동기화 실패"}
            self.stop_event.wait(3)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
