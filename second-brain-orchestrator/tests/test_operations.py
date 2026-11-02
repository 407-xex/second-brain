import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.circuit_breaker import CircuitBreaker, error_signature
from app.config import Settings
from app.database import Database
from app.execution_gate import ExecutionGate, GateError, load_policy, protected_changes
from app.runner import Runner
from bootstrap_project import bootstrap


class OperationsTests(unittest.IsolatedAsyncioTestCase):
    def test_error_normalization_and_event_deduplication(self):
        a = '2026-01-01T12:30:01 Error: /tmp/a/main.py:12:4 AssertionError: expected 2'
        b = '2026-02-03T13:40:02 Error: /home/b/main.py:99:8 AssertionError: expected 2'
        self.assertEqual(error_signature(a), error_signature(b))
        self.assertNotEqual(error_signature(a), error_signature(b.replace('expected 2', 'expected 3')))
        breaker = CircuitBreaker()
        for i in range(3):
            event = json.dumps({'type': 'tool_use', 'part': {'id': str(i), 'state': {
                'status': 'completed', 'output': a, 'metadata': {'exit': 1}}}})
            breaker.event(event)
            breaker.event(event)
        self.assertEqual(breaker.trip['count'], 3)

    def test_new_tests_do_not_allow_existing_tests_or_configs(self):
        before = {'tests/old.py': 'old', 'test_existing.py': 'old'}
        after = {'tests/old.py': 'changed', 'tests/new.py': 'new',
                 'tests/conftest.py': 'new', 'tests/config.ts': 'new'}
        self.assertEqual(protected_changes(before, after, allow_new_tests=True),
                         ['test_existing.py', 'tests/config.ts', 'tests/conftest.py', 'tests/old.py'])
        self.assertIn('tests/new.py', protected_changes(before, after))
        self.assertIn('tests/new.py', protected_changes(before, after, ['tests/new.py'], True))

    def test_bootstrap_is_draft_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'repo'
            root.mkdir()
            (root/'package.json').write_text(json.dumps({'scripts': {'test': 'vitest run', 'build': 'vite build'}}))
            (root/'pnpm-lock.yaml').touch()
            (root/'src').mkdir()
            (root/'src/pay.ts').touch()
            targets = bootstrap(root, 'demo', Path(temp)/'policies')
            policy = json.loads(targets[1].read_text())
            self.assertEqual(policy['verify'][0], ['pnpm', 'run', 'test'])
            self.assertIn('src/pay.ts', targets[0].read_text())
            with self.assertRaisesRegex(GateError, 'DRAFT'):
                load_policy(targets[1])
            with self.assertRaises(ValueError):
                bootstrap(root, 'demo', Path(temp)/'policies')
            policy.update(draft=False, allowNewTests='true')
            targets[1].write_text(json.dumps(policy))
            with self.assertRaisesRegex(GateError, 'allowNewTests'):
                load_policy(targets[1])

    async def test_same_model_review_is_clean_and_uses_strict_options(self):
        for model, expected in [('gpt-4.1', {'temperature': 0}), ('o3-mini', {'reasoning_effort': 'high'}),
                                ('gpt-5', {'reasoning_effort': 'high'})]:
            settings = Settings('test', 'planner', Path('/unused/db'), Path('/unused/projects'),
                                code_model='openai/'+model, review_model=model)
            gate = ExecutionGate(SimpleNamespace(settings=settings))
            create = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                content=json.dumps({'passed': False, 'reason': 'bug', 'maintenance': 'map'})))]))
            client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
            context = AsyncMock()
            context.__aenter__.return_value = client
            with patch('app.execution_gate.AsyncOpenAI', return_value=context):
                await gate.review('requirement', 'diff', [])
            payload = create.call_args.kwargs
            for key, value in expected.items():
                self.assertEqual(payload[key], value)
            self.assertEqual(len(payload['messages']), 2)
            self.assertEqual(set(json.loads(payload['messages'][1]['content'])),
                             {'requirement', 'diff', 'execution_logs'})
            self.assertNotIn('temperature' if 'reasoning_effort' in expected else 'reasoning_effort', payload)

    async def test_worker_is_killed_on_third_failure_before_deadline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            binary = root/'fake-worker'
            binary.write_text(f'#!{sys.executable}\n'+'''import json, time
for i in range(3):
    print(json.dumps({'type':'tool_use', 'part':{'id':str(i), 'state':{
        'status':'completed', 'output':'Error: repeated compiler failure', 'metadata':{'exit':1}}}}), flush=True)
time.sleep(30)
''')
            binary.chmod(0o700)
            settings = Settings('test', 'planner', root/'db', root/'projects', binary=str(binary), code_timeout=20)
            runner = Runner(settings, Database(settings.database))
            breaker = CircuitBreaker()
            started = time.monotonic()
            result = await runner._run('chat', 'demo', 'build', breaker=breaker)
            self.assertEqual(result['status'], 'blocked')
            self.assertEqual(result['circuit_breaker']['count'], 3)
            self.assertLess(time.monotonic()-started, 10)
