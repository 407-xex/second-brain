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
                    {'passed':True,'retry':False,'items':[{'task':'제목 변경','status':'completed','detail':'확인 완료'}],'correction':''}])))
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
                    {'passed':False,'retry':True,'items':[{'task':'선택지 추가','status':'failed','detail':'모바일에서 선택할 수 없습니다.'}],
                      'correction':'모바일에서 선택이 안 되는 문제를 고려해서 선택지를 추가해줘.'},
                    {'passed':True,'retry':False,'items':[{'task':'선택지 추가','status':'completed','detail':'수정 성공'}],'correction':''}])))
            catalog = SimpleNamespace(scan=AsyncMock())
            workflow = Workflow(service,catalog)
            result = await workflow.execute('chat',{'name':'demo','path':folder},
                                            {'request':'선택지 추가','spec':'위, 아래, 밑 선택지를 추가해줘.'})
            self.assertEqual(service.runner.run.await_count,2)
            self.assertIn('- 🟩 선택지 추가 - 성공: 수정 성공', result['reply'])
            self.assertIn('위, 아래, 밑',service.runner.run.call_args.args[2])
            self.assertIn('모바일',service.runner.run.call_args.args[2])
            catalog.scan.assert_not_called()

    async def test_result_review_requires_checklist_report(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            selection = SimpleNamespace(json=AsyncMock(return_value={
                'passed': True, 'retry': False, 'items': [
                    {'task':'app.py 수정','status':'completed','detail':'파일을 수정했습니다.'},
                    {'task':'변경 확인','status':'unverified','detail':'실행하지 않았습니다.'}],
                'correction': ''}))
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock(return_value={
                'status': 'success', 'files': {'created': [], 'modified': ['app.py'], 'deleted': []}})),
                selection=selection)
            workflow = Workflow(service, SimpleNamespace(scan=AsyncMock()))

            result = await workflow.execute('chat', {'name': 'demo', 'path': folder},
                                            {'request': '파일을 수정해줘', 'spec': 'app.py를 수정해줘'})

            instruction = selection.json.await_args.args[0]
            self.assertIn('task, status, detail', instruction)
            self.assertIn('- 🟩', result['reply'])
            self.assertIn('- ⬜️', result['reply'])
            self.assertNotIn('한 일', result['reply'])
            self.assertIn('Git 변경 목록에 없다는 이유만으로 실패로 판단하지 마세요', instruction)

    async def test_gate_result_is_also_rewritten_as_a_checklist(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            selection = SimpleNamespace(json=AsyncMock(return_value={
                'passed': True, 'retry': False, 'items': [
                    {'task': '격리 작업 폴더 검증', 'status': 'completed', 'detail': '독립 검증을 통과했습니다.'},
                    {'task': '원본 프로젝트 반영', 'status': 'unverified', 'detail': '명시적 병합이 남아 있습니다.'}],
                'correction': ''}))
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock(return_value={
                'status': 'awaiting_integration', 'verified': True,
                'message': '독립 검증 통과', 'files': {'created': [], 'modified': [], 'deleted': []}})),
                selection=selection)
            workflow = Workflow(service, SimpleNamespace(scan=AsyncMock()))

            result = await workflow.execute('chat', {'name': 'demo', 'path': folder},
                                            {'request': '파일을 수정해줘', 'spec': 'app.py를 수정해줘'})

            self.assertEqual(selection.json.await_count, 1)
            self.assertIn('- 🟩 격리 작업 폴더 검증 - 성공:', result['reply'])
            self.assertIn('- ⬜️ 원본 프로젝트 반영 - 미확인:', result['reply'])
            self.assertFalse(result['completed'])

    async def test_isolated_build_is_not_completed_before_integration(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock(return_value={
                'status': 'awaiting_integration', 'verified': False,
                'files': {'created': ['app.py'], 'modified': [], 'deleted': []}})),
                selection=SimpleNamespace(json=AsyncMock(return_value={
                    'passed': True, 'retry': False,
                    'items': [{'task': '격리 변경 검토', 'status': 'unverified', 'detail': '반영 승인이 남아 있습니다.'}],
                    'correction': ''})))
            catalog = SimpleNamespace(scan=AsyncMock())
            workflow = Workflow(service, catalog)
            result = await workflow.execute('chat', {'name': 'demo', 'path': folder},
                                            {'request': '파일을 수정해줘', 'spec': 'app.py를 수정해줘'})
            self.assertFalse(result['completed'])
            catalog.scan.assert_not_called()

    async def test_build_refreshes_catalog_only_when_files_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog',Path(folder))
            service = SimpleNamespace(database=db,runner=SimpleNamespace(run=AsyncMock(return_value={
                'status':'success', 'files':{'created':['new.py'], 'modified':[], 'deleted':[]}})),
                selection=SimpleNamespace(json=AsyncMock(return_value={
                    'passed':True,'retry':False,'items':[{'task':'파일 추가','status':'completed','detail':'확인 완료'}],'correction':''})))
            catalog = SimpleNamespace(scan=AsyncMock(return_value={'analyzed':1}))
            workflow = Workflow(service,catalog)

            result = await workflow.execute('chat',{'name':'blog','path':folder},
                                            {'request':'파일 추가','spec':'파일을 추가해줘.'})

            await asyncio.gather(*workflow.refresh_tasks)
            catalog.scan.assert_awaited_once_with('blog', folder)
            self.assertEqual(result['runs'][0]['analysis_update'], {'status':'scheduled'})

    async def test_spec_keeps_relevant_constraints_without_full_history(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog', Path(folder))
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock()),
                selection=SimpleNamespace(json=AsyncMock(return_value={
                    'action':'task', 'reply':'계획', 'spec':'dashboard/app.py에서 진행 상황 열기 버튼만 넓히고 기존 동작은 유지한다.',
                    'target_kind':'existing', 'target_project':'blog'})))
            workflow = Workflow(service, SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat', 'blog')
            history = [
                {'role':'user', 'content':'dongas.txt에 돈가스 역사를 추가해줘'},
                {'role':'assistant', 'content':'체크리스트 형식으로 보고합니다.'},
                {'role':'user', 'content':'답변 보고가 아니라 지시서에서 관계없는 말을 빼줘'},
            ]

            plan = await workflow.dispatch(SimpleNamespace(conversation_id='chat',
                message='dashboard/app.py의 진행 상황 열기 버튼만 넓히고 기존 동작은 유지해줘',
                history=history, work_mode='plan', approval_id=None))

            saved = workflow.take_plan_approval('chat', plan['approval']['id'])
            self.assertIn('dashboard/app.py', saved['spec'])
            self.assertIn('기존 동작은 유지', saved['spec'])
            self.assertNotIn('dongas.txt', saved['spec'])
            self.assertNotIn('체크리스트 형식', saved['spec'])

    async def test_server_execution_resolves_actual_target(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog', Path(folder))
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock(
                return_value={'status':'success','final_reply':'http://localhost:3000','output':'raw log'})),
                selection=SimpleNamespace(json=AsyncMock(side_effect=[
                    {'action':'task','reply':'시작','spec':'서버 켜줘','target_project':'blog'},
                    {'passed':True,'retry':False,'items':[{'task':'서버 시작','status':'completed','detail':'http://localhost:3000'}],'correction':''}])))
            workflow = Workflow(service, SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat', 'blog')
            result = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='서버 켜줘',
                work_mode='build', fast_execution=True, history=[
                    {'role':'user', 'content':'디자인은 유지하고 높이만 20px로 바꿔'},
                    {'role':'assistant', 'content':'수정했다고 보고했지만 화면 확인은 못 함'}]))
            self.assertIn('http://localhost:3000', result['reply'])
            service.runner.run.assert_awaited_once()
            delivered = service.runner.run.call_args.args[2]
            self.assertTrue(delivered.endswith('\n서버 켜줘'))
            self.assertNotIn('디자인은 유지하고 높이만 20px로 바꿔', delivered)
            self.assertNotIn('화면 확인은 못 함', delivered)
            self.assertEqual(service.selection.json.await_count, 2)

    async def test_refresh_does_not_block_build_response(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            gate = asyncio.Event()
            service = SimpleNamespace(database=db,
                selection=SimpleNamespace(json=AsyncMock(return_value={
                    'passed':True,'retry':False,'items':[{'task':'서버 시작','status':'completed','detail':'started'}],'correction':''})),
                runner=SimpleNamespace(run=AsyncMock(
                return_value={'status':'success','final_reply':'started','output':'raw log','files':{'created':['app.py']}})))
            catalog = SimpleNamespace(scan=AsyncMock(side_effect=lambda *args: None))
            async def refresh(*args):
                await gate.wait()
            catalog.scan.side_effect = refresh
            workflow = Workflow(service,catalog)
            result = await asyncio.wait_for(workflow.execute('chat',{'name':'blog','path':folder},
                {'spec':'start','request':'start','fast_execution':True}), timeout=1)
            self.assertIn('- 🟩 서버 시작 - 성공: started', result['reply'])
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
                    {'passed':True,'retry':False,'items':[{'task':'제목 변경','status':'completed','detail':'변경 완료'}],'correction':''}])))
            workflow = Workflow(service, SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat', 'blog')
            plan = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='제목 변경', history=[],
                work_mode='plan', approval_id=None))
            self.assertIn('approval', plan)
            self.assertNotIn('실행 여부를 선택하세요', plan['reply'])
            result = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='허용', history=[],
                work_mode='build', approval_id=plan['approval']['id']))
            self.assertIn('- 🟩 제목 변경 - 성공: 변경 완료', result['reply'])
            service.runner.run.assert_awaited_once()

    async def test_new_question_invalidates_unapproved_plan(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            db.register('blog', Path(folder))
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock()),
                selection=SimpleNamespace(json=AsyncMock(side_effect=[
                    {'action':'task','reply':'계획','spec':'제목을 변경해줘',
                     'target_kind':'existing','target_project':'blog'},
                    {'action':'answer','reply':'새 질문 답변'}])))
            workflow = Workflow(service, SimpleNamespace(scan=AsyncMock()))
            workflow.bind('chat', 'blog')
            plan = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='제목 변경', history=[],
                work_mode='plan', approval_id=None))

            await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='다른 질문', history=[],
                work_mode='plan', approval_id=None))
            stale = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='허용', history=[],
                work_mode='build', approval_id=plan['approval']['id']))

            self.assertIn('만료', stale['reply'])
            service.runner.run.assert_not_awaited()

    async def test_unknown_approval_never_falls_through_to_build(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder)/'db')
            service = SimpleNamespace(database=db, runner=SimpleNamespace(run=AsyncMock()),
                selection=SimpleNamespace(json=AsyncMock()))
            workflow = Workflow(service, SimpleNamespace(scan=AsyncMock()))

            result = await workflow.dispatch(SimpleNamespace(conversation_id='chat', message='허용', history=[],
                work_mode='build', approval_id='a' * 32))

            self.assertIn('실행하지 않았습니다', result['reply'])
            service.runner.run.assert_not_awaited()
            service.selection.json.assert_not_awaited()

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
                    {'passed':True,'retry':False,'items':[{'task':'구조 만들기','status':'completed','detail':'구조 완료'}],'correction':''},
                    {'passed':True,'retry':False,'items':[{'task':'스타일 다듬기','status':'completed','detail':'스타일 완료'}],'correction':''}])))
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
