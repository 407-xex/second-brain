import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from api import server
from storage.memory_graph import build_graph, node_id


class MemoryGraphTests(unittest.TestCase):
    def test_file_grouping_and_edges(self):
        store = SimpleNamespace(chunks=[{"file": "a.md"}, {"file": "a.md"}, {"file": "b.md"}],
                                vectors=np.array([[1., 0.], [1., 0.], [.8, .6]]))
        graph = build_graph(store)
        self.assertEqual(len(graph["nodes"]), 2)
        self.assertEqual(graph["nodes"][0]["chunks"], 2)
        self.assertEqual(len(graph["edges"]), 1)
        self.assertAlmostEqual(graph["edges"][0]["score"], .8)
        self.assertEqual(graph["nodes"][0]["id"], node_id({"file": "a.md"}))
        self.assertEqual(build_graph(SimpleNamespace(chunks=[])), {"nodes": [], "edges": []})

    def test_stream_emits_actual_sources_before_answer(self):
        chunk = {"metadata": {"file": "a.md"}, "text": "example", "score": .9}
        store = SimpleNamespace(chunks=[{"file": "a.md"}], search=lambda *args: [chunk])
        intent = SimpleNamespace(clarification=None, start_date=None, end_date=None, query="test")
        server.app.state.vector_store = store
        with patch.object(server, "analyze", return_value=intent), \
                patch.object(server.mathbong_client, "ask", return_value="answer"):
            response = TestClient(server.app).post("/ask/stream", json={"question": "test"})
        import json
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(events[0]['type'], 'status')
        self.assertTrue(any(e.get('message','').endswith('답변 생성 중') for e in events))
        events = [e for e in events if e['type'] != 'status']
        self.assertEqual([e["type"] for e in events], ["retrieved", "answer"])
        self.assertEqual(events[0]["sources"], events[1]["sources"])
        self.assertEqual(events[0]["sources"][0]["node_id"], node_id(chunk["metadata"]))

    def test_keywords_belong_to_their_file(self):
        store = SimpleNamespace(chunks=[{"file": "a.md", "text": "천문학 우주 우주 망원경"},
                                        {"file": "b.md", "text": "천문학 관측 별자리"}],
                                vectors=np.array([[1., 0.], [.8, .6]]))
        with patch("storage.memory_graph.extract_concepts", return_value=[
                {"label": "우주", "category": "주제", "evidence": "우주"}]):
            graph = build_graph(store)
        files = {n["id"] for n in graph["nodes"] if n["kind"] == "file"}
        keywords = [n for n in graph["nodes"] if n["kind"] == "keyword"]
        self.assertTrue(keywords)
        for keyword in keywords:
            self.assertTrue(set(keyword["parents"]) <= files)
            self.assertTrue(any(e["source"] in keyword["parents"] and
                                e["target"] == keyword["id"] and e["kind"] == "contains"
                                for e in graph["edges"]))
        universe = next(n for n in keywords if n["label"] == "우주")
        self.assertEqual(universe["category"], "주제")
        self.assertEqual(universe["evidence"], "우주")
        self.assertEqual(len(keywords), 1)
        self.assertEqual(len(universe["parents"]), 2)

    def test_distinct_keywords_connect_through_source_passage(self):
        text = "추석에 할머니와 할머니집에 갔다."
        store = SimpleNamespace(chunks=[{"file": "a.md", "text": text}], vectors=np.array([[1., 0.]]))
        with patch("storage.memory_graph.extract_concepts", return_value=[
                {"label": word, "category": "주제", "evidence": text}
                for word in ("추석", "할머니", "할머니집")]):
            graph = build_graph(store)
        relations = [e for e in graph["edges"] if e["kind"] == "keyword_relation"]
        self.assertEqual(len(relations), 3)
        self.assertTrue(all(e["files"] == [node_id({"file": "a.md"})] for e in relations))

    def test_stream_error_releases_lock(self):
        with patch.object(server, "_ask_serial", side_effect=RuntimeError("test")):
            response = TestClient(server.app).post("/ask/stream", json={"question": "test"})
        self.assertIn('"type": "error"', response.text)
        self.assertFalse(server._request_lock.locked())


if __name__ == "__main__":
    unittest.main()
