import asyncio
from typing import Literal
from .workflow import Workflow
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from openai import AsyncOpenAI
from pydantic import BaseModel, Field, field_validator

from .config import Settings
from .database import Database
from .finder import FolderPicker
from .runner import Runner
from .service import Service
from .catalog import Catalog
from openai import OpenAIError


class FolderRequest(BaseModel):
    project_name: str = Field(pattern=r'^[a-z0-9][a-z0-9_-]{0,63}$')
    path: str = Field(min_length=1)


class DispatchRequest(BaseModel):
    attachment_paths: list[str] = Field(default_factory=list, max_length=16)
    work_mode: Literal['plan','build','staged_build'] = 'plan'
    staged_action: Literal['continue'] | None = None
    approval_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    conversation_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    message: str = Field(min_length=1,max_length=20000)
    history: list[dict] = Field(default_factory=list,max_length=12)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    conversation_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")

    @field_validator("message")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("메시지를 입력해주세요.")
        return value.strip()


def create_app(settings=None, client=None, folder_picker=None):
    @asynccontextmanager
    async def lifespan(app):
        config = settings or Settings.load()
        provider = client or AsyncOpenAI(api_key=config.api_key or "not-configured",
                                         timeout=config.api_timeout, max_retries=1,
                                         base_url=config.base_url,
                                         default_headers={"User-Agent": "second-brain-orchestrator/1.0"})
        database = Database(config.database)
        with database.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS brain_conversations (brain_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL)')
        app.state.service = Service(config, database, Runner(config, database), provider)
        app.state.catalog = Catalog(config, database, provider)
        app.state.workflow = Workflow(app.state.service, app.state.catalog)
        from .github import GitHub
        app.state.github = GitHub(database)
        app.state.folder_picker = folder_picker or FolderPicker()
        yield
        app.state.github.close()
        tasks = list(app.state.service.tasks) + list(app.state.workflow.refresh_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if client is None:
            await provider.close()

    app = FastAPI(title="Second Brain Orchestrator", version="1.0.0", lifespan=lifespan)

    @app.get('/projects')
    def projects():
        return app.state.service.database.projects()

    @app.get('/github/auth')
    def github_auth():
        return app.state.github.auth()

    @app.post('/github/login')
    def github_login():
        try:
            return app.state.github.start_login()
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post('/projects/{name}/github')
    async def github_project(name: str, body: dict):
        async with app.state.service.runner.locks.setdefault(name, asyncio.Lock()):
            try:
                return await asyncio.to_thread(app.state.github.run, name,
                    str(body.get('action', 'status')), str(body.get('repository', '')),
                    str(body.get('version', '')))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None

    @app.get('/project-graph')
    def project_graph():
        from .project_graph import build
        return build(app.state.service.database)

    @app.get('/projects/{name}/files')
    def files(name: str):
        return app.state.service.database.files(name)

    @app.post('/projects/register')
    async def register(body: FolderRequest):
        try:
            return await app.state.catalog.scan(body.project_name, body.path)
        except ValueError as exc:
            from .redaction import redact
            raise HTTPException(400, redact(str(exc))) from None
        except OSError:
            raise HTTPException(400, '폴더를 읽을 수 없습니다. 존재 여부와 접근 권한을 확인해주세요.') from None
        except OpenAIError:
            raise HTTPException(502, '분석 API 호출에 실패했습니다. 다시 실행하면 저장된 분석 이후부터 진행합니다.') from None

    @app.post('/projects/select-folder')
    async def select_folder():
        try:
            path = await app.state.folder_picker.choose()
            if path is None:
                raise HTTPException(409, '폴더 선택을 취소했습니다.')
            return await app.state.catalog.select(path)
        except ValueError as exc:
            from .redaction import redact
            raise HTTPException(400, redact(str(exc))) from None
        except OSError:
            raise HTTPException(400, '폴더를 읽을 수 없습니다. 존재 여부와 접근 권한을 확인해주세요.') from None
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from None
        except OpenAIError:
            raise HTTPException(502, '분석 API 호출에 실패했습니다. 다시 실행하면 저장된 분석 이후부터 진행합니다.') from None

    @app.post('/dispatch')
    async def dispatch(body: DispatchRequest):
        try:
            if not body.approval_id and not body.staged_action:
                state = app.state.workflow.state(body.conversation_id)
                names = state.get('projects', [])
                if len(names) == 1:
                    async with app.state.service.runner.locks.setdefault(names[0], asyncio.Lock()):
                        result = await asyncio.to_thread(app.state.github.chat, body.message, names)
                else:
                    result = await asyncio.to_thread(app.state.github.chat, body.message, names)
                if result is not None:
                    return result
            return await app.state.workflow.dispatch(body)
        except (OpenAIError,ValueError,OSError):
            raise HTTPException(502,'프로젝트 분석 또는 검토에 실패했습니다. 실행 결과는 작업 기록에서 확인해주세요.') from None

    @app.post('/dispatch/stream')
    async def dispatch_stream(body: DispatchRequest):
        import json
        from fastapi.responses import StreamingResponse
        from .progress import listener
        queue = asyncio.Queue()
        async def run():
            from .usage import current
            usages = []
            usage_token = current.set(usages)
            token = listener.set(queue.put_nowait)
            try:
                result = await dispatch(body)
                await queue.put({'type':'result','result':result,'usage':usages})
            except HTTPException as exc:
                await queue.put({'type':'error','detail':exc.detail,'usage':usages})
            except Exception:
                await queue.put({'type':'error','detail':'프로젝트 작업 중 오류가 발생했습니다.'})
            finally:
                listener.reset(token)
                current.reset(usage_token)
                await queue.put(None)
        async def stream():
            task = asyncio.create_task(run())
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    yield json.dumps(item,ensure_ascii=False)+'\n'
            finally:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task,return_exceptions=True)
        return StreamingResponse(stream(),media_type='application/x-ndjson')

    @app.post('/conversation/{identifier}/approvals/invalidate')
    async def invalidate_approvals(identifier: str):
        async with app.state.workflow.locks.setdefault(identifier, asyncio.Lock()):
            invalidated = app.state.workflow.invalidate_plan_approvals(identifier)
        return {'invalidated': invalidated}

    @app.post('/conversation/{identifier}/approvals/decline')
    async def decline_approval(identifier: str, body: dict):
        approval_id = body.get('approval_id')
        async with app.state.workflow.locks.setdefault(identifier, asyncio.Lock()):
            declined = app.state.workflow.decline_plan_approval(identifier, approval_id)
        return {'declined': declined}

    @app.get('/conversation-project/{identifier}')
    def bound_project(identifier: str):
        return app.state.workflow.state(identifier)

    @app.post('/conversation-project/{identifier}')
    async def bind_project(identifier: str, body: dict):
        async with app.state.workflow.locks.setdefault(identifier, asyncio.Lock()):
            try:
                if 'projects' in body:
                    app.state.workflow.bind_projects(identifier, body['projects'])
                else:
                    app.state.workflow.bind(identifier, body.get('project'))
                return app.state.workflow.state(identifier)
            except ValueError as exc:
                raise HTTPException(400,str(exc)) from None

    async def legacy_dispatch(body: DispatchRequest):
        service = app.state.service
        async with service.locks.setdefault('brain:'+body.conversation_id, asyncio.Lock()):
            with service.database.connect() as db:
                row = db.execute('SELECT conversation_id FROM brain_conversations WHERE brain_id=?',(body.conversation_id,)).fetchone()
            identifier = row['conversation_id'] if row else None
            state = service.database.selection(identifier) if identifier else {}
            try:
                if not state.get('pending'):
                    decision = await service.selection.json(
                        '사용자가 실제 코드/프로그램/자동화 도구를 생성하거나 수정/실행해 달라는 요청이면 {"development":true}, '
                        '일반 대화, 학습 자료 검색, 단순 설명/질문이면 {"development":false}. 이전 대화는 지시 대상을 해석할 때만 사용하세요.',
                        {'message':body.message,'history':body.history,'selected_project':state.get('selected')})
                    if decision.get('development') is not True:
                        return {'handled':False}
                if identifier is None:
                    identifier = service.database.conversation()
                    with service.database.connect() as db:
                        db.execute('INSERT INTO brain_conversations VALUES (?,?)',(body.conversation_id,identifier))
                    for item in body.history:
                        if item.get('role') in ('user','assistant') and isinstance(item.get('content'),str):
                            service.database.add(identifier, {'role':item['role'],'content':item['content']})
                result = await service.chat(body.message,identifier)
                return {'handled':True, **result}
            except (OpenAIError,ValueError,IndexError):
                raise HTTPException(502,'개발 요청 분류에 실패했습니다. 잠시 후 다시 시도해주세요.') from None

    @app.post("/chat")
    async def chat(body: ChatRequest):
        try:
            return await app.state.service.chat(body.message, body.conversation_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="대화를 찾을 수 없습니다.") from None

    return app


app = create_app()
