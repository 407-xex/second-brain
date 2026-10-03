"""File-level graph derived from the same vectors used for retrieval."""

import hashlib

import numpy as np
from storage.key_concepts import extract_concepts


def file_key(metadata):
    return str(metadata.get("source_path") or metadata.get("file")
               or metadata.get("filename") or metadata.get("id") or "unknown")


def node_id(metadata):
    return hashlib.sha256(file_key(metadata).encode()).hexdigest()[:24]


def build_graph(store):
    groups = {}
    for index, chunk in enumerate(store.chunks):
        metadata = chunk.get("metadata", chunk)
        key = node_id(metadata)
        if key not in groups:
            groups[key] = {"id": key, "label": str(metadata.get("file") or
                          metadata.get("filename") or file_key(metadata)),
                          "date": metadata.get("date"), "indices": []}
        groups[key]["indices"].append(index)
    if not groups:
        return {"nodes": [], "edges": []}
    entries = list(groups.values())
    vectors = np.array([store.vectors[item["indices"]].mean(axis=0) for item in entries])
    vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    centered = vectors - vectors.mean(axis=0)
    # PCA provides a stable semantic overview; edges retain actual cosine scores.
    _, axes = np.linalg.eigh(centered.T @ centered)
    positions = centered @ axes[:, -2:]
    positions /= max(float(np.abs(positions).max()), 1e-6)
    nodes = [{"id": item["id"], "kind": "file", "label": item["label"], "date": item["date"],
              "chunks": len(item["indices"]), "x": float(pos[0]), "y": float(pos[1])}
             for item, pos in zip(entries, positions)]
    edges = []
    seen = set()
    # Blockwise similarity avoids allocating a full file-by-file matrix.
    for start in range(0, len(nodes), 128):
        scores = vectors[start:start + 128] @ vectors.T
        for offset, row in enumerate(scores):
            index = start + offset
            row[index] = -np.inf
            count = min(3, len(nodes) - 1)
            if not count:
                continue
            neighbors = np.argpartition(-row, count - 1)[:count]
            for other in neighbors:
                pair = tuple(sorted((index, int(other))))
                if pair in seen or row[other] <= 0:
                    continue
                seen.add(pair)
                edges.append({"source": nodes[index]["id"], "target": nodes[other]["id"],
                              "score": float(row[other]), "kind": "similarity"})
    keywords = {}
    relations = {}
    for parent, entry in zip(list(nodes), entries):
        texts = [store.chunks[i].get("text", "") for i in entry["indices"]]
        concepts = extract_concepts("\n".join(texts))
        local = []
        for rank, concept in enumerate(concepts):
            word = concept["label"]
            normalized = " ".join(word.casefold().split())
            key = "keyword:" + hashlib.sha256(normalized.encode()).hexdigest()[:24]
            if key not in keywords:
                keywords[key] = {"id": key, "kind": "keyword", **concept,
                                 "parents": [], "evidence_by_file": {}, "x": parent["x"], "y": parent["y"]}
                nodes.append(keywords[key])
            node = keywords[key]
            if parent["id"] in node["parents"]:
                continue
            node["parents"].append(parent["id"])
            node["evidence_by_file"][parent["id"]] = concept["evidence"]
            local.append((key, concept))
            edges.append({"source": parent["id"], "target": key, "kind": "contains", "score": 1.0})
        # Co-occurrence is evidence of association, not an invented factual relationship.
        import re
        passages = [part for text in texts for part in re.split(r"[.!?\n]+", text) if part.strip()]
        for i, (left, a) in enumerate(local):
            for right, b in local[i + 1:]:
                if not any(a["label"].casefold() in p.casefold() and
                           b["label"].casefold() in p.casefold() for p in passages):
                    continue
                pair = tuple(sorted((left, right)))
                relations.setdefault(pair, set()).add(parent["id"])
    for (left, right), sources in relations.items():
        edges.append({"source": left, "target": right, "kind": "keyword_relation",
                      "score": 1.0, "files": sorted(sources), "relation": "co_occurrence"})
    return {"nodes": nodes, "edges": edges}
