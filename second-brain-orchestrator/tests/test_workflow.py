import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.database import Database
from app.workflow import Workflow


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_approval_and_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog',Path(folder))
            service = SimpleNamespace(database=db,runner=SimpleNamespace(run=AsyncMock(return_value={'status':'success'})),
                selection=SimpleNamespace(json=AsyncMock(side_effect=[
                    {'action':'change','reply':'제목 변경','spec':'제목만 변경'},
                    {'passed':True,'reply':'확인 완료'}])))
            workflow = Workflow(service,SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat','blog')
            body = SimpleNamespace(conversation_id='chat',message='제목 변경',history=[],work_mode='execute',approval_id=None)
            proposal = await workflow.dispatch(body)
            service.runner.run.assert_not_called()
            body.approval_id = proposal['approval_id']
            await workflow.dispatch(body)
            await workflow.dispatch(body)
            service.runner.run.assert_awaited_once()

    async def test_discussion_cannot_execute(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog',Path(folder))
            service = SimpleNamespace(database=db,runner=SimpleNamespace(run=AsyncMock()),
                selection=SimpleNamespace(json=AsyncMock(return_value={'action':'change','reply':'변경 제안','spec':'edit'})))
            workflow = Workflow(service,SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat','blog')
            result = await workflow.dispatch(SimpleNamespace(conversation_id='chat',message='수정',history=[],work_mode='discuss',approval_id=None))
            self.assertNotIn('approval_id',result)
            service.runner.run.assert_not_called()
