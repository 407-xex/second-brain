"""study 폴더만 읽어 별도의 메모리 인덱스로 검색한다."""

import logging
import os
from pathlib import Path

import numpy as np
from storage.retrieval import relevant_indices
from storage.keywords import extract_keywords, file_keywords, keyword_overlap


class StudyStore:
    def __init__(self, root: str, embedding_store):
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir() or self.root.name.casefold() != "study":
            raise ValueError("STUDY_PATH에 존재하는 study 폴더를 지정하세요.")
        diary = os.getenv("OBSIDIAN_VAULT_PATH", "").strip()
        if diary:
            diary_root = Path(diary).expanduser().resolve()
            if self.root.is_relative_to(diary_root) or diary_root.is_relative_to(self.root):
                raise ValueError("study와 일기 폴더는 서로 포함되지 않는 별도 폴더여야 합니다.")
        self.embedding_store = embedding_store
        self.chunks = []
        for path in sorted(self.root.rglob("*.md")):
            relative = path.relative_to(self.root)
            if any(part.startswith(".") for part in relative.parts):
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(self.root):
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                logging.getLogger(__name__).warning("study 파일 읽기 실패: %s", relative)
                continue
            for offset in range(0, len(text), 900):
                part = text[offset:offset + 1000].strip()
                if part:
                    self.chunks.append({"text": part, "metadata": {
                        "file": f"study/{relative.as_posix()}", "section": "study", "char_count": len(part),
                        "source_path": str(path.resolve())}})
        self.vectors = None
        self.file_indices = []
        self.file_keywords = []
        self.file_vectors = None
        self.file_keyword_vectors = None
        if self.chunks:
            with embedding_store._lock:
                self.vectors = embedding_store.model.encode(
                    [c["text"] for c in self.chunks], batch_size=16,
                    normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
            groups = {}
            for index, chunk in enumerate(self.chunks):
                chunk["metadata"]["keywords"] = extract_keywords(chunk["text"])
                groups.setdefault(chunk["metadata"]["source_path"], []).append(index)
            self.file_indices = list(groups.values())
            self.file_keywords = [file_keywords(self.chunks[indices[0]]["metadata"]["file"],
                                                [self.chunks[i] for i in indices])
                                  for indices in self.file_indices]
            for indices, keywords in zip(self.file_indices, self.file_keywords):
                for index in indices:
                    self.chunks[index]["metadata"]["file_keywords"] = keywords
            with embedding_store._lock:
                self.file_keyword_vectors = embedding_store.model.encode(
                    [" ".join(items) or " " for items in self.file_keywords], batch_size=16,
                    normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)

    def search(self, query: str, top_k: int | None = None) -> list[dict]:
        if self.vectors is None:
            return []
        with self.embedding_store._lock:
            vector = self.embedding_store.model.encode(query, normalize_embeddings=True,
                                                       convert_to_numpy=True, show_progress_bar=False)
        scores = self.vectors @ vector
        file_scores = self.file_keyword_vectors @ vector
        file_scores += np.array([0.35 * keyword_overlap(query, keywords)
                                 for keywords in self.file_keywords])
        files = relevant_indices(file_scores)
        eligible = [i for file_index in files for i in self.file_indices[file_index]]
        indices = (relevant_indices(scores, eligible) if top_k is None
                   else np.asarray(eligible)[np.argsort(-scores[eligible], kind="stable")[:top_k]])
        return [{**self.chunks[i], "score": float(scores[i])} for i in indices]
