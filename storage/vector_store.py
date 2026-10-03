"""JSON 청크의 코사인 유사도 검색."""

import json
import os
from pathlib import Path
from threading import Lock

import numpy as np
from storage.retrieval import relevant_indices
from storage.keywords import extract_keywords, file_keywords, keyword_overlap
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
from sentence_transformers import SentenceTransformer

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"


class VectorStore:
    # 저장된 벡터를 검증하고 검색 모델을 한 번 로드한다.
    def __init__(self, data_path: str | Path | None = None) -> None:
        path = Path(data_path) if data_path is not None else PROJECT_ROOT / "data/embedded_chunks.json"
        if data_path is None and not path.exists():
            path = PROJECT_ROOT / "embedded_chunks.json"
        self.data_path = path
        try:
            with path.open(encoding="utf-8") as source:
                self.chunks = json.load(source)
        except (OSError, ValueError) as exc:
            raise ValueError(f"임베딩 데이터 로드 실패: {path}: {exc}") from exc
        if not isinstance(self.chunks, list):
            raise ValueError("청크 리스트가 필요합니다.")
        if not self.chunks:
            self.model = SentenceTransformer(MODEL_NAME, local_files_only=True)
            self.vectors = np.empty((0, self.model.get_sentence_embedding_dimension()), dtype=np.float32)
            self._lock = Lock()
            return
        for index, chunk in enumerate(self.chunks):
            if not isinstance(chunk, dict) or not isinstance(chunk.get("text"), str):
                raise ValueError(f"청크 {index}: 문자열 text가 필요합니다.")
            if not isinstance(chunk.get("embedding"), list):
                raise ValueError(f"청크 {index}: embedding 리스트가 필요합니다.")
        try:
            vectors = np.asarray([chunk["embedding"] for chunk in self.chunks], dtype=np.float32)
        except (ValueError, TypeError) as exc:
            raise ValueError("임베딩은 같은 차원의 숫자 리스트여야 합니다.") from exc
        if vectors.ndim != 2 or not vectors.shape[1] or not np.isfinite(vectors).all():
            raise ValueError("임베딩 차원 또는 값이 올바르지 않습니다.")
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.isfinite(norms).all() or np.any(norms == 0):
            raise ValueError("임베딩에 영벡터 또는 유효하지 않은 크기가 있습니다.")
        self.vectors = vectors / norms
        self.model = SentenceTransformer(MODEL_NAME, local_files_only=True)
        if self.model.get_sentence_embedding_dimension() != vectors.shape[1]:
            raise ValueError("저장된 임베딩 차원이 검색 모델과 다릅니다.")
        self._lock = Lock()
        self.refresh_file_index()

    def refresh_file_index(self) -> None:
        """Build semantic file vectors from content and its extracted keyword set."""
        groups = {}
        for index, chunk in enumerate(self.chunks):
            chunk["keywords"] = extract_keywords(chunk["text"])
            groups.setdefault(chunk.get("file", ""), []).append(index)
        self.file_indices = list(groups.values())
        self.file_keywords = []
        for indices in self.file_indices:
            first = self.chunks[indices[0]]
            keywords = first.get("file_keywords")
            if not isinstance(keywords, list) or not all(isinstance(word, str) for word in keywords):
                keywords = file_keywords(first.get("file", ""), [self.chunks[i] for i in indices])
                for index in indices:
                    self.chunks[index]["file_keywords"] = keywords
            self.file_keywords.append(keywords)
        if not self.file_indices:
            self.file_vectors = np.empty((0, self.vectors.shape[1]), dtype=np.float32)
            self.file_keyword_vectors = self.file_vectors.copy()
            return
        keyword_texts = [" ".join(items) or " " for items in self.file_keywords]
        with self._lock:
            keyword_vectors = self.model.encode(keyword_texts, convert_to_numpy=True,
                                                show_progress_bar=False, batch_size=16)
        norms = np.linalg.norm(keyword_vectors, axis=1, keepdims=True)
        self.file_keyword_vectors = keyword_vectors / np.maximum(norms, 1e-12)

    # 같은 모델로 질문을 변환하고 코사인 유사도 내림차순으로 반환한다.
    def search(self, query: str, top_k: int | None = None,
               start_date: str | None = None, end_date: str | None = None) -> list[dict]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("비어 있지 않은 질문을 입력하세요.")
        if top_k is not None and (isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1):
            raise ValueError("top_k는 1 이상의 정수여야 합니다.")
        eligible = [i for i, chunk in enumerate(self.chunks)
                    if (start_date is None and end_date is None) or (
                        isinstance(chunk.get("date"), str) and len(chunk["date"]) == 10
                        and (start_date is None or chunk["date"] >= start_date)
                        and (end_date is None or chunk["date"] <= end_date))]
        if not eligible:
            return []
        with self._lock:
            vector = self.model.encode(query, convert_to_numpy=True, show_progress_bar=False)
        norm = np.linalg.norm(vector)
        if not np.isfinite(vector).all() or not np.isfinite(norm) or norm == 0:
            raise ValueError("질문 임베딩이 유효하지 않습니다.")
        scores = np.clip(self.vectors @ (vector / norm), -1, 1)
        # File selection intentionally uses stored file metadata before inspecting chunk meaning.
        file_scores = self.file_keyword_vectors @ (vector / norm)
        file_scores += np.array([0.35 * keyword_overlap(query, keywords)
                                 for keywords in self.file_keywords])
        eligible_set = set(eligible)
        file_candidates = [i for i, indices in enumerate(self.file_indices)
                           if eligible_set.intersection(indices)]
        selected_files = set(relevant_indices(file_scores, file_candidates,
                                               include_all=start_date is not None).tolist())
        # Preserve literal entities even when embeddings confuse similar diary entries.
        terms = extract_keywords(query)
        literal = [i for i in eligible if any(
            len(term) >= 3 and term in self.chunks[i]["text"].casefold() for term in terms)]
        if literal and start_date is None:
            indices = sorted(literal, key=lambda i: -scores[i])
            if top_k is not None:
                indices = indices[:top_k]
            return [{"text": self.chunks[i]["text"], "score": float(scores[i]),
                     "metadata": {k: v for k, v in self.chunks[i].items()
                                  if k not in ("text", "embedding")}} for i in indices]
        eligible = [i for file_index in selected_files for i in self.file_indices[file_index]
                    if i in eligible_set]
        if not eligible:
            return []
        if top_k is None:
            indices = relevant_indices(scores, eligible, include_all=start_date is not None)
        else:
            indices = np.asarray(eligible)[np.argsort(-scores[eligible], kind="stable")[:top_k]]
        return [
            {"text": self.chunks[index]["text"], "score": float(scores[index]),
             "metadata": {key: value for key, value in self.chunks[index].items()
                          if key not in ("text", "embedding")}}
            for index in indices
        ]


if __name__ == "__main__":
    for result in VectorStore().search("최근에 힘들었던 일이 뭐야?"):
        print(json.dumps(result, ensure_ascii=False, indent=2))
