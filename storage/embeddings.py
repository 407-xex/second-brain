"""Shared local embedding model for study retrieval."""

import os
from threading import Lock


class Embeddings:
    def __init__(self):
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(
            "paraphrase-multilingual-MiniLM-L12-v2", local_files_only=True)
        self._lock = Lock()
