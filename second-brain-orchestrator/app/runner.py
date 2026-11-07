import asyncio
import os
import re
import signal
import hashlib
import json
from pathlib import Path
from uuid import uuid4
from .redaction import redact, write_redacted
from .progress import report


class Runner:
    @staticmethod
    def final_reply(output):
        """Extract the last assistant text turn, excluding tool and progress output."""
        messages = {}
        last = None
        for line in output.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get('type') != 'text':
                continue
            part = event.get('part', {})
            if not isinstance(part, dict) or not isinstance(part.get('text'), str):
                continue
            last = part.get('messageID') or part.get('id') or 'final'
            messages.setdefault(last, {})[part.get('id', 'text')] = part['text']
        text = '\n\n'.join(messages.get(last, {}).values())
        return re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text).strip()

    @staticmethod
    def snapshot(root):
        result = {}
        for directory, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = [d for d in dirs if d not in {'.git','.venv','venv','node_modules','__pycache__','dist','build','data','logs','.next','.cache','coverage'} and not (Path(directory)/d).is_symlink()]
            for name in names:
                file = Path(directory)/name
                if file.is_symlink():
                    continue
                try:
                    digest = hashlib.sha256()
                    with file.open('rb') as handle:
                        while chunk := handle.read(65536):
                            digest.update(chunk)
                    result[str(file.relative_to(root))] = digest.hexdigest()
                except OSError:
                    continue
        return result

    def __init__(self, settings, database):
        self.settings, self.database = settings, database
        self.locks = {}

    async def run(self, conversation, project_name, spec):
        if not isinstance(project_name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", project_name):
            return {"status": "error", "message": "프로젝트 이름은 영문 소문자, 숫자, 밑줄, 하이픈으로 정해주세요."}
        if not isinstance(spec, str) or not spec.strip() or len(spec) > 300000:
            return {"status": "error", "message": "작업 지시서가 비어 있거나 너무 깁니다."}
        async with self.locks.setdefault(project_name, asyncio.Lock()):
            policy_path = self.settings.database.parent / 'policies' / f'{project_name}.json'
            # Every Build runs away from the live project, including projects without QA.
            if not policy_path.exists():
                return await self._run_isolated(conversation, project_name, spec)
            from .execution_gate import ExecutionGate
            return await ExecutionGate(self).run(conversation, project_name, spec)

    async def git(self, cwd, *args, env=None):
        process = await asyncio.create_subprocess_exec(
            'git', *args, cwd=cwd, env=env, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT)
        output = await process.communicate()
        text = output[0].decode('utf-8', errors='replace')
        if process.returncode:
            raise ValueError('GIT_ISOLATION: ' + text[-1000:])
        return text

    async def git_state(self, root):
        """Fingerprint contents, not just porcelain flags, before an approved apply."""
        diff = await self.git(root, 'diff', '--binary', 'HEAD')
        untracked = await self.git(root, 'ls-files', '--others', '--exclude-standard', '-z')
        digest = hashlib.sha256(diff.encode()).hexdigest()
        files = {}
        for value in untracked.split('\0'):
            if not value:
                continue
            path = Path(root) / value
            if path.is_file() and not path.is_symlink():
                files[value] = hashlib.sha256(path.read_bytes()).hexdigest()
        return hashlib.sha256(json.dumps({'diff': digest, 'untracked': files}, sort_keys=True).encode()).hexdigest()

    async def _run_isolated(self, conversation, name, spec):
        project = next((p for p in self.database.projects() if p['name'] == name), None)
        root = Path(project['path']) if project else self.settings.projects / name
        result = {'status': 'blocked', 'verified': False,
                  'files': {'created': [], 'modified': [], 'deleted': []}}
        if not root.is_dir():
            result['message'] = 'ISOLATION_UNAVAILABLE: 등록된 프로젝트 폴더가 없습니다. 원본 실행은 하지 않았습니다.'
            return result
        run_id = None
        try:
            top = (await self.git(root, 'rev-parse', '--show-toplevel')).strip()
            if Path(top).resolve() != root.resolve():
                raise ValueError('ISOLATION_UNAVAILABLE: 등록 폴더가 독립 Git 저장소 루트가 아닙니다. 원본 실행은 하지 않았습니다.')
            head = (await self.git(root, 'rev-parse', 'HEAD')).strip()
            run_dir = self.settings.database.parent / 'isolated-runs' / uuid4().hex
            run_dir.mkdir(parents=True)
            # Use a private index to capture local work without touching the user's index.
            env = dict(os.environ, GIT_INDEX_FILE=str((run_dir / 'index').resolve()),
                       GIT_AUTHOR_NAME='Second Brain', GIT_AUTHOR_EMAIL='local@second-brain',
                       GIT_COMMITTER_NAME='Second Brain', GIT_COMMITTER_EMAIL='local@second-brain')
            await self.git(root, 'read-tree', 'HEAD', env=env)
            await self.git(root, 'add', '-A', env=env)
            tree = (await self.git(root, 'write-tree', env=env)).strip()
            baseline = (await self.git(root, 'commit-tree', tree, '-p', head,
                                       '-m', 'Isolated execution baseline', env=env)).strip()
            original_state = await self.git_state(root)
            worktree = (run_dir / 'worktree').resolve()
            await self.git(root, 'worktree', 'add', '--detach', str(worktree), baseline)
            result = await self._run(conversation, name, spec, worktree=worktree)
            run_id = result.get('run_id')
            result.update(worktree=str(worktree), baseline_head=head,
                          original_state=original_state, isolation_dir=str(run_dir))
            if result.get('status') != 'success':
                result['message'] = result.get('message', 'WORKER_FAILED: 격리 작업이 완료되지 않았습니다.')
                return result
            await self.git(worktree, 'add', '-A')
            diff = await self.git(worktree, 'diff', '--cached', '--binary', baseline)
            if not diff:
                result.update(status='blocked', message='EMPTY_CHANGE: 격리 작업에서 저장된 변경이 없습니다.')
                return result
            patch = run_dir / 'change.patch'
            patch.write_text(diff + '\n', encoding='utf-8')
            result.update(status='awaiting_integration', verified=False,
                          diff_path=str(patch),
                          message='격리 작업 결과를 보관했습니다. 원본에는 반영하지 않았습니다. 검토 후 반영 승인을 요청하세요.')
            return result
        except (OSError, ValueError) as exc:
            result['message'] = str(exc)
            return result
        finally:
            # _run records the worker result first; persist the enclosing isolation state too.
            if run_id:
                self.database.finish(run_id, name, result)

    async def integrate(self, run_id):
        record = self.database.run(run_id)
        if record is None or not isinstance(record.get('result'), dict):
            return {'status': 'blocked', 'message': 'INTEGRATION_NOT_FOUND: 반영할 실행 기록을 찾지 못했습니다.'}
        result = record['result']
        if result.get('status') != 'awaiting_integration' or not result.get('diff_path'):
            return {'status': 'blocked', 'message': 'INTEGRATION_NOT_READY: 승인 대기 중인 격리 변경이 아닙니다.'}
        project = next((p for p in self.database.projects() if p['name'] == record['project_name']), None)
        if project is None:
            return {'status': 'blocked', 'message': 'INTEGRATION_PROJECT_MISSING: 원본 프로젝트를 찾지 못했습니다.'}
        root = Path(project['path'])
        patch = Path(result['diff_path'])
        async with self.locks.setdefault(record['project_name'], asyncio.Lock()):
            try:
                if not patch.is_file():
                    raise ValueError('INTEGRATION_PATCH_MISSING: 보관된 변경 patch가 없습니다.')
                if await self.git_state(root) != result.get('original_state'):
                    raise ValueError('INTEGRATION_CONFLICT: 작업 시작 후 원본 프로젝트가 변경되었습니다. 자동 반영하지 않았습니다. diff를 재검토하세요.')
                await self.git(root, 'apply', '--index', '--binary', str(patch))
                result.update(status='integrated', integrated=True,
                              message='승인된 격리 변경을 원본 작업 트리에 적용했습니다.')
                self.database.finish(run_id, record['project_name'], result)
                return result
            except (OSError, ValueError) as exc:
                return {'status': 'conflict', 'message': str(exc), 'run_id': run_id,
                        'diff_path': result.get('diff_path')}

    async def _run(self, conversation, name, spec, *, worktree=None, port=None, breaker=None):
        settings = self.settings
        root = settings.projects.resolve()
        path = root / name
        registered = next((p for p in self.database.projects() if p['name'] == name), None)
        if registered:
            path = Path(registered['path'])
        original_path = path
        if worktree is not None:
            path = worktree
        run_id = uuid4().hex
        result = {"run_id": run_id, "project_name": name, "status": "error"}
        process = None
        started = False
        try:
            if path.is_symlink() or (worktree is None and not registered and path.resolve().parent != root):
                raise ValueError("잘못된 프로젝트 경로입니다.")
            if registered and not path.is_dir():
                raise ValueError('등록된 프로젝트 폴더가 없습니다.')
            path.mkdir(parents=True, exist_ok=True)
            before = await asyncio.to_thread(self.snapshot, path)
            run_dir = settings.database.parent / "runs" / run_id
            run_dir.mkdir(parents=True)
            spec_path = run_dir / "spec.md"
            # The configured provider can drop arguments on parallel tool calls.
            tool_protocol = (
                '\n\n도구 호출 호환성 지침: 도구는 반드시 한 번에 하나씩 순차 호출하세요. '
                '한 응답에 여러 도구 호출을 보내거나 병렬 호출 래퍼를 사용하지 마세요. '
                '각 도구 결과를 받은 뒤 다음 도구를 호출하세요. '
                'shell에는 command, read에는 path 등 필수 인자를 명시하세요. '
                '이 지침은 병렬 탐색 권장보다 우선합니다.\n'
            )
            spec_path.write_text(redact(spec + tool_protocol), encoding="utf-8")
            self.database.start(run_id, conversation, name, original_path, spec_path)
            started = True
            result.update(project_path=str(path), spec_path=str(spec_path))
            # Select the project through subprocess cwd; run does not support --dir.
            args = [settings.binary, "run", "첨부한 인계 문서의 이전 작업 맥락, 현재 사용자 원문, 유지 조건을 읽고 작업하세요. 최신 요청이 과거 요청보다 우선합니다. 실제 폴더 구조와 로컬 변경을 확인해 원인과 구현 방법을 판단하세요. UI 변경은 브라우저 도구가 사용 가능하면 화면도 검증하고, 불가능하면 미확인이라고 보고하세요. 실제 변경, 실행한 검증과 남은 문제를 간결하게 보고하세요."]
            if settings.code_model:
                args += ["--model", settings.code_model]
            args += ["--format", "json", "--file", str(spec_path)]
            log_path = run_dir / "output.log"
            with log_path.open("w", encoding="utf-8") as log:
                env = dict(os.environ)
                if port is not None:
                    env.update(PORT=str(port), SECOND_BRAIN_PORT=str(port))
                process = await asyncio.create_subprocess_exec(
                    *args, cwd=path, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                    stdin=asyncio.subprocess.DEVNULL, env=env, start_new_session=(os.name != "nt"))
                async def on_line(line):
                    if breaker and breaker.event(line):
                        report('동일 오류 3회 누적 · 실행 조기 종료')
                        await self.stop(process)
                reader = asyncio.create_task(write_redacted(process.stdout, log, on_line))
                report(f'OpenCode 프로세스 실행됨 · PID {process.pid} · 결과 대기 중')
                try:
                    await asyncio.wait_for(process.wait(), timeout=settings.code_timeout)
                    result.update(status="success" if process.returncode == 0 else "error",
                                  returncode=process.returncode)
                except asyncio.TimeoutError:
                    await self.stop(process)
                    result.update(status="timeout", message="작업 시간이 초과되었습니다. 일부 파일은 생성되었을 수 있습니다.")
                finally:
                    if process.returncode is None:
                        await self.stop(process)
                    await reader
                if breaker and breaker.trip:
                    result.update(status='blocked', message='CIRCUIT_BREAKER: 동일 오류 3회 누적',
                                  circuit_breaker=breaker.trip)
            with log_path.open("rb") as log:
                log.seek(0, 2)
                length = log.tell()
                log.seek(max(0, length - 16000))
                output = log.read().decode("utf-8", errors="replace")
                if settings.api_key:
                    output = output.replace(settings.api_key, "[REDACTED]")
                output = re.sub(r"sk-[A-Za-z0-9_-]+", "[REDACTED]", output)
                result.update(output=output,
                              output_truncated=length > 16000, log_path=str(log_path))
            after = await asyncio.to_thread(self.snapshot, path)
            report('OpenCode 종료 · 실행 전후 파일 변경 비교 중')
            result['files'] = {'created':sorted(after.keys()-before.keys()),
                               'deleted':sorted(before.keys()-after.keys()),
                               'modified':sorted(k for k in before.keys() & after.keys() if before[k]!=after[k])}
            result['cli_process'] = {'pid':process.pid,'returncode':process.returncode,'running':process.returncode is None}
            full_output = redact(log_path.read_text(encoding='utf-8', errors='replace'))
            result['final_reply'] = self.final_reply(full_output)
            plain_output = re.sub(r'\x1b\[[0-9;]*m', '', full_output)
            tool_error = bool(re.search(
                r'SchemaError\(Missing key|permission requested: doom_loop|'
                r'The \w+ tool was called with invalid arguments', plain_output))
            result['tool_error_detected'] = tool_error
            if result['status'] == 'success' and tool_error and not any(result['files'].values()):
                result.update(status='error', message='파일 변경 없이 도구 호출 오류가 기록되었습니다.')
            if result['status'] != 'success':
                result.update(output=full_output, output_truncated=False)
        except FileNotFoundError:
            result.update(status="not_installed", message="OpenCode를 찾지 못했습니다. 설치 및 OPENCODE_BIN 설정을 확인해주세요.")
        except asyncio.CancelledError:
            if process:
                await self.stop(process)
            result.update(status="interrupted", message="서버 종료로 작업이 중단되었습니다.")
            raise
        except (OSError, ValueError) as exc:
            result.update(message=f"작업을 실행하지 못했습니다: {exc}")
        finally:
            if started:
                self.database.finish(run_id, name, result)
        return redact(result)

    @staticmethod
    async def stop(process):
        if process.returncode is None:
            try:
                if os.name != "nt":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
            except ProcessLookupError:
                pass
        await process.wait()
