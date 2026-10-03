"""Embed chunks.json with a multilingual SentenceTransformer model."""

import json
import os
import time
from pathlib import Path

from storage.keywords import extract_keywords, file_keywords


MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"


def main() -> int:
    started = time.perf_counter()
    root = Path(__file__).resolve().parent
    source = root / "chunks.json"
    destination = root / "embedded_chunks.json"

    try:
        with source.open(encoding="utf-8") as handle:
            chunks = json.load(handle)
        if not isinstance(chunks, list):
            raise ValueError("chunks.json은 청크 딕셔너리의 리스트여야 합니다.")
        grouped = {}
        for index, chunk in enumerate(chunks):
            if not isinstance(chunk, dict) or not isinstance(chunk.get("text"), str):
                raise ValueError(f"청크 인덱스 {index}: 문자열 text 필드가 필요합니다.")
            chunk["keywords"] = extract_keywords(chunk["text"])
            grouped.setdefault(chunk.get("file", ""), []).append(chunk)
        for filename, file_chunks in grouped.items():
            keywords = file_keywords(filename, file_chunks)
            for chunk in file_chunks:
                chunk["file_keywords"] = keywords
    except (OSError, UnicodeError, ValueError) as error:
        print(f"청크 읽기 실패: {error}")
        return 1

    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as error:
        print(".venv/bin/pip install sentence-transformers tqdm 를 먼저 실행하세요")
        print(f"라이브러리 불러오기 실패: {error}")
        return 1

    try:
        print(f"모델 로딩: {MODEL_NAME} (로컬 캐시 전용)")
        model = SentenceTransformer(MODEL_NAME, local_files_only=True)
        dimension = model.get_sentence_embedding_dimension()
        if chunks:
            # SentenceTransformer displays its batch progress using tqdm.
            embeddings = model.encode(
                [chunk["text"] for chunk in chunks],
                batch_size=32,
                show_progress_bar=True,
                convert_to_numpy=True,
            )
            dimension = embeddings.shape[1]
            for chunk, embedding in zip(chunks, embeddings):
                chunk["embedding"] = embedding.tolist()

        with destination.open("w", encoding="utf-8") as handle:
            json.dump(chunks, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except Exception as error:
        print(f"임베딩 또는 저장 실패 ({type(error).__name__}): {error}")
        return 1

    print(f"\n전체 청크 수: {len(chunks)}개")
    print(f"임베딩 벡터 차원: {dimension}")
    print(f"처리 시간 (모델 로딩 및 저장 포함): {time.perf_counter() - started:.2f}초")
    print(f"저장 위치: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
