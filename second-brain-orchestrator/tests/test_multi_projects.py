import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.database import Database
from app.workflow import Workflow


class MultiProjectTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = Database(self.root / 'db')
        for name in ('frontend', 'backend'):
            folder = self.root / name
            folder.mkdir()
            (folder / 'README.md').write_text(name, encoding='utf-8')
            self.db.register(name, folder)
            self.db.save_file(name, 'README.md', 'digest', name, {})
        self.service = SimpleNamespace(database=self.db,
            runner=SimpleNamespace(run=AsyncMock(return_value={'status':'success'})),
            selection=SimpleNamespace(json=AsyncMock()))
        self.catalog = SimpleNamespace(scan=AsyncMock())
        self.workflow = Workflow(self.service, self.catalog)

    def body(self, mode='plan'):
        return SimpleNamespace(conversation_id='chat', message='프로젝트 비교', history=[], work_mode=mode)

    def test_bindings_persist_and_are_isolated(self):
        self.workflow.bind_projects('chat', ['frontend', 'backend', 'frontend'])
        self.workflow.bind('other', 'backend')
        restored = Workflow(self.service, self.catalog)
        self.assertEqual(restored.state('chat')['projects'], ['frontend', 'backend'])
        restored.bind_projects('chat', ['backend'])
        self.assertEqual(restored.state('other')['projects'], ['backend'])
        restored.bind_projects('chat', [])
        self.assertEqual(Workflow(self.service, self.catalog).state('chat')['projects'], [])

    def test_migrates_legacy_binding(self):
        with self.db.connect() as db:
            db.execute('INSERT INTO brain_workflow VALUES (?,?,NULL)', ('legacy', 'frontend'))
        self.assertEqual(Workflow(self.service, self.catalog).state('legacy')['projects'], ['frontend'])

    def test_invalid_binding_preserves_selection(self):
        self.workflow.bind('chat', 'frontend')
        for value in (['missing'], 'frontend', [None]):
            with self.assertRaises(ValueError):
                self.workflow.bind_projects('chat', value)
        self.assertEqual(self.workflow.state('chat')['projects'], ['frontend'])

    async def test_retrieves_both_projects_with_distinct_provenance(self):
        self.workflow.bind_projects('chat', ['frontend', 'backend'])
        self.service.selection.json.return_value = {'action':'answer', 'reply':'비교 결과'}
        await self.workflow.dispatch(self.body())
        payload = self.service.selection.json.call_args.args[1]
        self.assertEqual([p['name'] for p in payload['projects']], ['frontend', 'backend'])
        self.assertEqual({f['project'] for f in payload['files']}, {'frontend', 'backend'})
        self.assertEqual({f['content'] for f in payload['files']}, {'frontend', 'backend'})
        self.service.runner.run.assert_not_called()

    async def test_build_runs_only_selected_target(self):
        self.workflow.bind_projects('chat', ['frontend', 'backend'])
        self.service.selection.json.side_effect = [
            {'action':'task', 'reply':'수정', 'spec':'수정 요청', 'target_project':'backend'},
            {'passed':True, 'retry':False, 'items':[{'task':'수정','status':'completed','detail':'완료'}], 'correction':''}]
        await self.workflow.dispatch(self.body('build'))
        self.assertEqual(self.service.runner.run.call_args.args[1], 'backend')
        self.catalog.scan.assert_not_called()
        self.assertEqual(self.service.selection.json.call_args_list[0].args[1]['files'], [])

    async def test_ambiguous_or_unbound_target_does_not_execute(self):
        self.workflow.bind_projects('chat', ['frontend', 'backend'])
        for target in (None, 'unbound'):
            self.service.selection.json.return_value = {
                'action':'task', 'reply':'수정', 'spec':'수정 요청', 'target_project':target}
            result = await self.workflow.dispatch(self.body('build'))
            self.assertIn('프로젝트를 지정', result['reply'])
        self.service.runner.run.assert_not_called()

    async def test_reference_does_not_limit_existing_target(self):
        self.workflow.bind('chat', 'frontend')
        self.service.selection.json.return_value = {'action':'task','reply':'수정','spec':'backend 수정','target_project':'backend'}
        self.workflow.execute = AsyncMock(return_value={'reply':'완료'})
        await self.workflow.dispatch(self.body('build'))
        self.assertEqual(self.workflow.execute.call_args.args[1]['name'], 'backend')
        self.assertEqual(self.workflow.state('chat')['projects'], ['frontend'])

    async def test_new_project_uses_products_not_reference_folder(self):
        self.workflow.bind('chat', 'frontend')
        self.service.settings = SimpleNamespace(projects=self.root/'products')
        self.service.selection.json.return_value = {'action':'task','reply':'생성','spec':'별도 앱 생성',
            'target_kind':'new','project_slug':'new-app'}
        self.workflow.execute = AsyncMock(return_value={'reply':'완료'})
        await self.workflow.dispatch(self.body('build'))
        project = self.workflow.execute.call_args.args[1]
        self.assertEqual(Path(project['path']).parent, (self.root/'products').resolve())
        self.assertTrue(Path(project['path']).is_dir())
        self.assertEqual(self.workflow.state('chat')['projects'], ['frontend'])
