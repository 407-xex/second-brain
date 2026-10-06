import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.database import Database
from app.workflow import Workflow


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_build_runs_without_approval(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog',Path(folder))
            service = SimpleNamespace(database=db,runner=SimpleNamespace(run=AsyncMock(return_value={'status':'success'})),
                selection=SimpleNamespace(json=AsyncMock(side_effect=[
                    {'action':'change','reply':'제목 변경','spec':'제목만 변경'},
                    {'passed':True,'retry':False,'reply':'확인 완료','correction':''}])))
            workflow = Workflow(service,SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat','blog')
            body = SimpleNamespace(conversation_id='chat',message='제목 변경',history=[],work_mode='build',approval_id=None)
            proposal = await workflow.dispatch(body)
            self.assertNotIn('approval_id',proposal)
            service.runner.run.assert_awaited_once()
            workflow.catalog.scan.assert_not_called()

    async def test_second_attempt_success_stops_without_analysis(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            service = SimpleNamespace(database=db,runner=SimpleNamespace(run=AsyncMock(return_value={'status':'success'})),
                selection=SimpleNamespace(json=AsyncMock(side_effect=[
                    {'passed':False,'retry':True,'reply':'모바일에서 선택이 안 됩니다.',
                     'correction':'모바일에서 선택이 안 되는 문제를 고려해서 선택지를 추가해줘.'},
                    {'passed':True,'retry':False,'reply':'수정 성공','correction':''}])))
            catalog = SimpleNamespace(scan=AsyncMock())
            workflow = Workflow(service,catalog)
            result = await workflow.execute('chat',{'name':'demo','path':folder},
                                            {'request':'선택지 추가','spec':'위, 아래, 밑 선택지를 추가해줘.'})
            self.assertEqual(service.runner.run.await_count,2)
            self.assertEqual(result['reply'],'수정 성공')
            self.assertIn('위, 아래, 밑',service.runner.run.call_args.args[2])
            self.assertIn('모바일',service.runner.run.call_args.args[2])
            catalog.scan.assert_not_called()

    async def test_discussion_cannot_execute(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog',Path(folder))
            service = SimpleNamespace(database=db,runner=SimpleNamespace(run=AsyncMock()),
                selection=SimpleNamespace(json=AsyncMock(return_value={'action':'change','reply':'변경 제안','spec':'edit'})))
            workflow = Workflow(service,SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat','blog')
            result = await workflow.dispatch(SimpleNamespace(conversation_id='chat',message='수정',history=[],work_mode='plan',approval_id=None))
            self.assertNotIn('approval_id',result)
            service.runner.run.assert_not_called()
