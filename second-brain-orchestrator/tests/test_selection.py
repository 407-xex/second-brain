import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from app.config import Settings
from app.database import Database
from app.project_selection import ProjectSelection


class SelectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_confirm_create_and_session_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = Settings('test', 'model', root/'db', root/'projects')
            db = Database(settings.database)
            cid = db.conversation()
            service = ProjectSelection(settings, db, None)
            service.json = AsyncMock(side_effect=[{'match': None}, {'create': True}, {'description': '블로그 자동화'}])
            args = {'project_name': 'blog', 'spec': 'original task'}
            selected, question = await service.choose(cid, '블로그 도구 만들어줘', args)
            self.assertIsNone(selected)
            self.assertIn('새 프로젝트', question)
            selected, question = await service.choose(cid, '응', args)
            self.assertEqual(selected['spec'], 'original task')
            self.assertEqual(selected['_description'], '블로그 자동화')
            path = settings.projects/'blog'
            path.mkdir(parents=True)
            db.start('run', cid, 'blog', path, root/'spec')
            db.describe('blog', selected['_description'])
            service.json.reset_mock()
            selected, _ = await service.choose(cid, '수정해줘', args)
            service.json.assert_not_called()
            self.assertEqual(selected['project_name'], 'blog')

    async def test_candidates_and_high_confidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = Settings('test', 'model', root/'db', root/'projects')
            db = Database(settings.database)
            cid = db.conversation()
            for name in ('blog', 'writer'):
                path = settings.projects/name
                path.mkdir(parents=True)
                db.start(name, cid, name, path, root/'spec')
            service = ProjectSelection(settings, db, None)
            service.json = AsyncMock(side_effect=[{'candidates':['blog','writer','invented']}, {'selected':'writer'}])
            args = {'project_name':'new-name', 'spec':'edit'}
            _, question = await service.choose(cid, '저번 블로그', args)
            self.assertNotIn('invented', question)
            selected, _ = await service.choose(cid, '두 번째', args)
            self.assertEqual(selected['project_name'], 'writer')
            db.save_selection(cid, {})
            service.json = AsyncMock(return_value={'match':'blog','confidence':'high'})
            selected, _ = await service.choose(cid, '블로그', args)
            self.assertEqual(selected['project_name'], 'blog')
