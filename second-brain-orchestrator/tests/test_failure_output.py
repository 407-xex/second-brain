import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.workflow import Workflow


class FailureOutputTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_exit_retried_and_limit_reported(self):
        workflow = object.__new__(Workflow)
        review = {'passed':False,'retry':True,'items':[{'task':'파일 읽기','status':'failed','detail':'인자를 고쳐야 합니다.'}],
                  'correction':'read 호출에 filePath를 지정하세요.'}
        workflow.service = SimpleNamespace(
            runner=SimpleNamespace(run=AsyncMock(return_value={
                'status':'error','returncode':1,'output':'SchemaError(Missing key)',
                'files':{'created':[],'deleted':[],'modified':[]}})),
            selection=SimpleNamespace(json=AsyncMock(return_value=review)))
        workflow.evidence = AsyncMock(return_value=[])
        result = await workflow.execute('chat',{'name':'demo'}, {'request':'inspect','spec':'read file'})
        self.assertEqual(workflow.service.runner.run.await_count,2)
        self.assertEqual(workflow.service.selection.json.await_count,2)
        self.assertIn(review['correction'],workflow.service.runner.run.call_args.args[2])
        self.assertIn('- 🟥 파일 읽기 - 실패: 인자를 고쳐야 합니다.', result['reply'])
        self.assertNotIn('총 2회', result['reply'])
        self.assertIn('read file',workflow.service.runner.run.call_args.args[2])
        self.assertIn('SchemaError',result['runs'][0]['output'])
        self.assertNotIn('SchemaError',result['reply'])

    async def test_failure_returns_output_without_model_rewrite(self):
        output = 'before\nSchemaError(Missing key at ["filePath"])\n```\nafter'
        workflow = object.__new__(Workflow)
        workflow.service = SimpleNamespace(runner=SimpleNamespace(run=AsyncMock(return_value={
            'status':'error', 'returncode':1, 'log_path':'/tmp/output.log', 'output':output})))
        workflow.service.selection = SimpleNamespace(json=AsyncMock(return_value={
            'passed':False,'retry':False,'items':[{'task':'명령 실행','status':'failed','detail':'실패 원인'}],'correction':''}))
        workflow.evidence = AsyncMock(return_value=[])
        workflow.catalog = SimpleNamespace(scan=AsyncMock())
        result = await workflow.execute('chat', {'name':'demo'}, {'request':'run', 'spec':'run'})
        self.assertEqual(output, result['runs'][0]['output'])
        self.assertEqual('/tmp/output.log', result['runs'][0]['log_path'])
        self.assertNotIn(output,result['reply'])
        self.assertEqual(result['plan'],'run')
        workflow.catalog.scan.assert_not_called()
