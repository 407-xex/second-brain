import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from openai import AsyncOpenAI
from pydantic import BaseModel, Field, field_validator

from .config import Settings
from .database import Database
from .runner import Runner
from .service import Service
from .catalog import Catalog
from fastapi.responses import FileResponse
from pathlib import Path
from openai import OpenAIError


class FolderRequest(BaseModel):
    project_name: str = Field(pattern=r'^[a-z0-9][a-z0-9_-]{0,63}$')
    path: str = Field(min_length=1)


class DispatchRequest(BaseModel):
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


def create_app(settings=None, client=None):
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
        yield
        tasks = list(app.state.service.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if client is None:
            await provider.close()

    app = FastAPI(title="Second Brain Orchestrator", version="1.0.0", lifespan=lifespan)

    @app.get('/')
    def index():
        return FileResponse(Path(__file__).with_name('index.html'))

    @app.get('/projects')
    def projects():
        return app.state.service.database.projects()

    @app.get('/projects/{name}/files')
    def files(name: str):
        return app.state.service.database.files(name)

    @app.post('/projects/register')
    async def register(body: FolderRequest):
        try:
            return await app.state.catalog.scan(body.project_name, body.path)
        except (OSError, ValueError):
            raise HTTPException(400, '폴더 경로와 프로젝트 이름을 확인해주세요. 분석이 일부 저장됐을 수 있습니다.') from None
        except OpenAIError:
            raise HTTPException(502, '분석 API 호출에 실패했습니다. 다시 실행하면 저장된 분석 이후부터 진행합니다.') from None

    @app.post('/dispatch')
    async def dispatch(body: DispatchRequest):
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
                        '일반 대화, 일기 검색, 단순 설명/질문이면 {"development":false}. 이전 대화는 지시 대상을 해석할 때만 사용하세요.',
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
