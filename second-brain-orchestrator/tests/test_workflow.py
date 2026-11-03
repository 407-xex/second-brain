import tempfile
import asyncio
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
                    {'action':'change','reply':'제목 변경','spec':'제목만 변경','target_project':'blog'},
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

    async def test_build_refreshes_catalog_only_when_files_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog',Path(folder))
            service = SimpleNamespace(database=db,runner=SimpleNamespace(run=AsyncMock(return_value={
                'status':'success', 'files':{'created':['new.py'], 'modified':[], 'deleted':[]}})),
                selection=SimpleNamespace(json=AsyncMock(return_value={
                    'passed':True,'retry':False,'reply':'확인 완료','correction':''})))
            catalog = SimpleNamespace(scan=AsyncMock(return_value={'analyzed':1}))
            workflow = Workflow(service,catalog)

            result = await workflow.execute('chat',{'name':'blog','path':folder},
                                            {'request':'파일 추가','spec':'파일을 추가해줘.'})

            await asyncio.gather(*workflow.refresh_tasks)
            catalog.scan.assert_awaited_once_with('blog', folder)
            self.assertEqual(result['runs'][0]['analysis_update'], {'status':'scheduled'})

    async def test_server_execution_resolves_actual_target(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog', Path(folder))
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock(
                return_value={'status':'success','final_reply':'http://localhost:3000','output':'raw log'})),
                selection=SimpleNamespace(json=AsyncMock(side_effect=[
                    {'action':'task','reply':'시작','spec':'서버 켜줘','target_project':'blog'},
                    {'passed':True,'retry':False,'reply':'http://localhost:3000','correction':''}])))
            workflow = Workflow(service, SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat', 'blog')
            result = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='서버 켜줘',
                work_mode='build', fast_execution=True, history=[]))
            self.assertIn('http://localhost:3000', result['reply'])
            service.runner.run.assert_awaited_once()

    async def test_refresh_does_not_block_build_response(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            gate = asyncio.Event()
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock(
                return_value={'status':'success','final_reply':'started','output':'raw log','files':{'created':['app.py']}})))
            catalog = SimpleNamespace(scan=AsyncMock(side_effect=lambda *args: None))
            async def refresh(*args):
                await gate.wait()
            catalog.scan.side_effect = refresh
            workflow = Workflow(service,catalog)
            result = await asyncio.wait_for(workflow.execute('chat',{'name':'blog','path':folder},
                {'spec':'start','request':'start','fast_execution':True}), timeout=1)
            self.assertEqual(result['reply'],'started')
            self.assertTrue(workflow.refresh_tasks)
            gate.set()
            await asyncio.gather(*workflow.refresh_tasks)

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

    async def test_plan_approval_executes_saved_target_without_new_prompt(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog', Path(folder))
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock(return_value={'status':'success'})),
                selection=SimpleNamespace(json=AsyncMock(side_effect=[
                    {'action':'task','reply':'계획','spec':'제목을 변경해줘','target_kind':'existing','target_project':'blog'},
                    {'passed':True,'retry':False,'reply':'변경 완료','correction':''}])))
            workflow = Workflow(service, SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat', 'blog')
            plan = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='제목 변경', history=[],
                work_mode='plan', approval_id=None))
            self.assertIn('approval', plan)
            self.assertNotIn('실행 여부를 선택하세요', plan['reply'])
            result = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='허용', history=[],
                work_mode='build', approval_id=plan['approval']['id']))
            self.assertEqual(result['reply'].split('\n\n')[0], '변경 완료')
            service.runner.run.assert_awaited_once()

    async def test_staged_build_runs_one_stage_then_waits_for_continue(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog', Path(folder))
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock(return_value={
                'status':'success', 'files':{'created':[], 'modified':[], 'deleted':[]}})),
                selection=SimpleNamespace(json=AsyncMock(side_effect=[
                    {'action':'task','reply':'단계 실행','target_project':'blog','spec':'전체 작업',
                     'stages':[{'title':'구조 만들기','spec':'HTML 구조를 만든다.'},
                               {'title':'스타일 다듬기','spec':'CSS UI를 다듬는다.'}]},
                    {'passed':True,'retry':False,'reply':'구조 완료','correction':''},
                    {'passed':True,'retry':False,'reply':'스타일 완료','correction':''}])))
            workflow = Workflow(service, SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat', 'blog')
            first = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='HTML 학습 사이트 제작',
                history=[], work_mode='staged_build'))
            self.assertEqual(service.runner.run.await_count, 1)
            self.assertEqual(first['staged_build']['status'], 'waiting')
            self.assertEqual(first['staged_build']['current_stage']['title'], '스타일 다듬기')
            self.assertEqual([(item['title'], item['status']) for item in first['staged_build']['stages']],
                             [('구조 만들기', 'completed'), ('스타일 다듬기', 'waiting')])
            second = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='다음 단계 실행',
                history=[], work_mode='staged_build', staged_action='continue'))
            self.assertEqual(service.runner.run.await_count, 2)
            self.assertEqual(second['staged_build']['status'], 'completed')
            self.assertEqual([item['status'] for item in second['staged_build']['stages']],
                             ['completed', 'completed'])
            self.assertEqual([item['title'] for item in second['staged_build']['completed_stages']], ['구조 만들기', '스타일 다듬기'])
