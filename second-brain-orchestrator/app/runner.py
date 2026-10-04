import asyncio
import os
import re
import signal
from pathlib import Path
from uuid import uuid4
from .redaction import redact, write_redacted


class Runner:
    def __init__(self, settings, database):
        self.settings, self.database = settings, database
        self.locks = {}

    async def run(self, conversation, project_name, spec):
        if not isinstance(project_name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", project_name):
            return {"status": "error", "message": "프로젝트 이름은 영문 소문자, 숫자, 밑줄, 하이픈으로 정해주세요."}
        if not isinstance(spec, str) or not spec.strip() or len(spec) > 50000:
            return {"status": "error", "message": "작업 지시서가 비어 있거나 너무 깁니다."}
        async with self.locks.setdefault(project_name, asyncio.Lock()):
            return await self._run(conversation, project_name, spec)

    async def _run(self, conversation, name, spec):
        settings = self.settings
        root = settings.projects.resolve()
        path = root / name
        registered = next((p for p in self.database.projects() if p['name'] == name), None)
        if registered:
            path = Path(registered['path'])
        run_id = uuid4().hex
        result = {"run_id": run_id, "project_name": name, "status": "error"}
        process = None
        started = False
        try:
            if path.is_symlink() or (not registered and path.resolve().parent != root):
                raise ValueError("잘못된 프로젝트 경로입니다.")
            if registered and not path.is_dir():
                raise ValueError('등록된 프로젝트 폴더가 없습니다.')
            path.mkdir(parents=True, exist_ok=True)
            run_dir = settings.database.parent / "runs" / run_id
            run_dir.mkdir(parents=True)
            spec_path = run_dir / "spec.md"
            spec_path.write_text(redact(spec), encoding="utf-8")
            self.database.start(run_id, conversation, name, path, spec_path)
            started = True
            result.update(project_path=str(path), spec_path=str(spec_path))
            args = [settings.binary, "run", "첨부한 작업 지시서를 구현하세요. 기존 파일을 먼저 확인하고 필요한 수정만 수행하세요. 구현 후 가능한 테스트를 실행하고 결과와 실행 방법을 설명하세요."]
            if settings.code_model:
                args += ["--model", settings.code_model]
            args += ["--file", str(spec_path)]
            log_path = run_dir / "output.log"
            with log_path.open("w", encoding="utf-8") as log:
                process = await asyncio.create_subprocess_exec(
                    *args, cwd=path, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                    stdin=asyncio.subprocess.DEVNULL, start_new_session=(os.name != "nt"))
                reader = asyncio.create_task(write_redacted(process.stdout, log))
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
