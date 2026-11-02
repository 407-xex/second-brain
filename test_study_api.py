import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from fastapi.testclient import TestClient

from api import server
from storage.study_store import StudyStore


class StudyAPITests(unittest.TestCase):
    def test_startup_and_project_dispatch_need_no_embedding_model(self):
        with patch('storage.embeddings.Embeddings') as embeddings:
            with TestClient(server.app) as client:
                self.assertEqual(client.get('/health').status_code, 200)
                self.assertIsNone(server.app.state.study_store)
                with patch('llm.orchestrator_bridge.dispatch', return_value={
                        'handled': True, 'reply': 'project answer', 'sources': []}) as dispatch:
                    response = client.post('/ask', json={
                        'question': '프로젝트 설명', 'conversation_id': 'a' * 32})
                    self.assertEqual(response.json()['answer'], 'project answer')
                    dispatch.assert_called_once()
                with patch('llm.orchestrator_bridge.call', return_value={'nodes': [], 'edges': []}):
                    self.assertEqual(client.get('/graph?mode=projects').status_code, 200)
            embeddings.assert_not_called()

    def test_study_store_builds_without_precomputed_index(self):
        from threading import Lock

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'Study'
            root.mkdir()
            (root / 'guide.md').write_text('Python programming guide', encoding='utf-8')
            model = Mock()
            model.encode.side_effect = lambda texts, **kwargs: (
                np.array([1., 0.]) if isinstance(texts, str)
                else np.tile([1., 0.], (len(texts), 1)))
            with patch('storage.embeddings.Embeddings', return_value=SimpleNamespace(
                    model=model, _lock=Lock())):
                store = StudyStore(str(root))
            results = store.search('Python')
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]['metadata']['section'], 'study')
            self.assertEqual(results[0]['text'], 'Python programming guide')
