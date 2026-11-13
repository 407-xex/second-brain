"""학습 자료 검색 및 프로젝트 작업 서버."""

import logging
import os
import sys
import json
import re
import time
import base64
from uuid import uuid4
from queue import Queue
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from threading import Lock, Thread
from typing import Literal

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from storage.study_store import StudyStore
from llm import mathbong_client
from storage.memory_graph import build_graph, node_id
from llm.current_time import local_now

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
logger = logging.getLogger(__name__)
_request_lock = Lock()
_models_lock = Lock()
_models_cache = {"models": [], "expires": 0.0}


# 시작 시 검색 모델과 데이터를 한 번만 준비한다.
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.study_store = None
    app.state.graphs = {}
    yield


app = FastAPI(title="Second Brain RAG", lifespan=lifespan)


class ProjectFolder(BaseModel):
    project_name: str = Field(pattern=r'^[a-z0-9][a-z0-9_-]{0,63}$')
    path: str = Field(min_length=1)


@app.get('/projects')
def project_list():
    from llm.orchestrator_bridge import call
    try:
        return call('/projects')
    except RuntimeError as exc:
        raise HTTPException(502,str(exc)) from exc


@app.get('/github/auth')
def github_auth():
    from llm.orchestrator_bridge import call
    try:
        return call('/github/auth')
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from None


@app.post('/github/login')
def github_login():
    from llm.orchestrator_bridge import call
    try:
        return call('/github/login', {})
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from None


@app.post('/projects/{name}/github')
def github_project(name: str, body: dict):
    from llm.orchestrator_bridge import call
    from urllib.parse import quote
    try:
        return call('/projects/' + quote(name, safe='') + '/github', body)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from None


@app.get('/conversation-project/{identifier}')
def conversation_project(identifier: str):
    from llm.orchestrator_bridge import call
    return call('/conversation-project/'+identifier)


@app.post('/conversation-project/{identifier}')
def bind_conversation_project(identifier: str, body: dict):
    from llm.orchestrator_bridge import call
    return call('/conversation-project/'+identifier,body)


@app.post('/conversation-approvals/{identifier}/invalidate')
def invalidate_conversation_approvals(identifier: str) -> dict:
    from llm.orchestrator_bridge import call
    return call('/conversation/'+identifier+'/approvals/invalidate', {})


@app.post('/conversation-approvals/{identifier}/decline')
def decline_conversation_approval(identifier: str, body: dict) -> dict:
    from llm.orchestrator_bridge import call
    return call('/conversation/'+identifier+'/approvals/decline', body)


@app.post('/projects/register')
def project_register(body: ProjectFolder):
    from llm.orchestrator_bridge import call
    try:
        return call('/projects/register',body.model_dump())
    except RuntimeError as exc:
        raise HTTPException(502,str(exc)) from exc


@app.post('/projects/select-folder')
def project_select_folder():
    from llm.orchestrator_bridge import call
    try:
        return call('/projects/select-folder', {})
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=12000)


class Attachment(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    text: str = Field(min_length=1, max_length=80_000)


class ImageGenerationRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4_000)
    aspect_ratio: Literal["1:1", "16:9", "9:16", "4:3", "3:4"] = "1:1"
    model: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"^\S+$")

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("이미지 설명을 입력하세요.")
        return value.strip()


class AskRequest(BaseModel):
    work_mode: Literal['plan','build'] = 'plan'
    approval_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    conversation_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    model_config = ConfigDict(extra="forbid")
    mode: Literal["study"] = "study"
    question: str = Field(min_length=1)
    top_k: int | None = Field(default=None, ge=1, strict=True)
    history: list[HistoryMessage] = Field(default_factory=list, max_length=12)
    workspace_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    model: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"^\S+$")
    images: list[str] = Field(default_factory=list, max_length=8)
    attachments: list[Attachment] = Field(default_factory=list, max_length=8)
    web_search: bool = False

    # 공백만 입력한 질문을 검증 단계에서 거부한다.
    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("질문을 입력하세요.")
        return value.strip()


class AskResponse(BaseModel):
    plan: str | None = None
    runs: list[dict] = Field(default_factory=list)
    approval_id: str | None = None
    approval: dict | None = None
    answer: str
    sources: list[dict]
    generated_image: dict | None = None


@app.post("/images/generate")
def image_generate(body: ImageGenerationRequest) -> dict:
    """Generate and retain an image locally for safe dashboard display."""
    try:
        image, mime_type = mathbong_client.generate_image(body.prompt, body.aspect_ratio, body.model)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(mime_type, ".png")
    image_id = uuid4().hex
    directory = Path(__file__).resolve().parents[1] / "data" / "generated-images"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{image_id}{suffix}"
    path.write_bytes(image)
    return {"id": image_id, "path": str(path), "mime_type": mime_type,
            "data_url": f"data:{mime_type};base64,{base64.b64encode(image).decode('ascii')}",
            "aspect_ratio": body.aspect_ratio, "prompt": body.prompt}


IMAGE_REQUEST = re.compile(
    r"(?:그림|이미지|삽화|일러스트|포스터|사진|image|illustration|draw|paint|generate)"
    r".{0,40}(?:그려|그려줘|만들어|생성|제작|보여|draw|paint|make|create|generate)|"
    r"(?:그려|그려줘|만들어|생성|제작|draw|paint|create|generate).{0,40}"
    r"(?:그림|이미지|삽화|일러스트|포스터|사진|image|illustration)|"
    r"(?:그려(?:줘|주세요)?|draw|paint)\b", re.IGNORECASE)


def is_image_request(question: str) -> bool:
    """Avoid routing ordinary mentions of images into image generation."""
    return bool(IMAGE_REQUEST.search(question))


def create_conversation_image(body: AskRequest) -> dict:
    prompt = mathbong_client.build_image_prompt(
        body.question, [message.model_dump() for message in body.history], body.model)
    return image_generate(ImageGenerationRequest(prompt=prompt, aspect_ratio="1:1"))


# 서버 상태 확인용 응답을 반환한다.
@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/time")
def current_time() -> dict:
    now = local_now()
    return {"now": now.isoformat(), "timezone": now.tzname(), "date": now.date().isoformat()}


@app.get("/models")
def models(refresh: bool = False) -> dict:
    default = os.getenv("MATHBONG_DEFAULT_MODEL", "bssm-codex-gpt-5.5")
    with _models_lock:
        if not refresh and time.monotonic() < _models_cache["expires"]:
            return {"models": _models_cache["models"], "default": default}
        try:
            available = mathbong_client.list_models()
            if not available:
                raise ValueError("API에서 사용 가능한 모델을 반환하지 않았습니다.")
            _models_cache.update(models=available, expires=time.monotonic() + 600)
            return {"models": available, "default": default}
        except (ValueError, RuntimeError) as exc:
            return {"models": _models_cache["models"], "default": default, "warning": str(exc)}


def get_store(request, mode="study"):
    if request.app.state.study_store is None:
        path = os.getenv("STUDY_PATH", "").strip()
        if not path:
            raise ValueError(".env에 STUDY_PATH를 지정하세요.")
        request.app.state.study_store = StudyStore(path)
    return request.app.state.study_store


@app.get("/graph")
def graph(request: Request, mode: Literal["study", "projects"] = "projects"):
    if mode == 'projects':
        from llm.orchestrator_bridge import call
        try:
            return call('/project-graph')
        except RuntimeError as exc:
            raise HTTPException(502,str(exc)) from exc
    if not _request_lock.acquire(timeout=300):
        raise HTTPException(status_code=503, detail="앞선 요청을 처리 중입니다.")
    try:
        if mode not in request.app.state.graphs:
            request.app.state.graphs[mode] = build_graph(get_store(request, mode))
        return request.app.state.graphs[mode]
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        _request_lock.release()


@app.post("/ask/stream")
def ask_stream(body: AskRequest, request: Request):
    events = Queue()

    def run():
        from llm.usage import current, totals
        usage_entries = []
        usage_token = current.set(usage_entries)
        acquired = False
        try:
            events.put({'type':'status','message':'요청 접수 · 앞선 작업 종료 대기 중'})
            acquired = _request_lock.acquire(timeout=300)
            if not acquired:
                raise HTTPException(status_code=503, detail="앞선 요청을 처리 중입니다.")
            result = _ask_serial(body, request, lambda sources: events.put(
                {"type": "retrieved", "sources": sources}),
                lambda message: events.put({'type':'status','message':message}))
            events.put({"type": "answer", **result.model_dump(), 'usage':totals(usage_entries)})
        except HTTPException as exc:
            events.put({"type": "error", "detail": exc.detail, 'usage':totals(usage_entries)})
        except Exception:
            logger.exception("스트리밍 답변 실패")
            events.put({"type": "error", "detail": "답변 생성 중 오류가 발생했습니다."})
        finally:
            current.reset(usage_token)
            if acquired:
                _request_lock.release()
            events.put(None)

    def stream():
        Thread(target=run, daemon=True).start()
        while True:
            event = events.get()
            if event is None:
                break
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")


def sources_for(chunks):
    return [{**c["metadata"], "node_id": node_id(c["metadata"]),
             "text": c["text"], "score": c["score"]} for c in chunks]


# 동기 검색 및 LLM 호출을 FastAPI 스레드풀에서 수행한다.
@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest, request: Request) -> AskResponse:
    # 여러 요청을 동시에 추론하지 않는다. 과도한 대기는 명확하게 종료한다.
    if not _request_lock.acquire(timeout=300):
        raise HTTPException(status_code=503, detail="앞선 요청을 처리 중입니다. 잠시 후 다시 시도하세요.")
    try:
        return _ask_serial(body, request)
    finally:
        _request_lock.release()


def _ask_serial(body: AskRequest, request: Request, on_retrieved=None, on_status=None) -> AskResponse:
    report = on_status or (lambda message: None)
    report('요청 처리 시작')
    if is_image_request(body.question):
        report('대화 맥락으로 이미지 프롬프트 작성 중')
        try:
            generated = create_conversation_image(body)
        except (ValueError, RuntimeError, HTTPException) as exc:
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            raise HTTPException(status_code=502, detail=detail) from exc
        report('이미지를 생성하고 저장했습니다')
        return AskResponse(answer='대화 맥락을 반영한 이미지를 생성했습니다.', sources=[],
                           generated_image=generated)
    if body.conversation_id and (body.images or body.attachments):
        from llm.orchestrator_bridge import dispatch
        directory = Path(__file__).resolve().parents[1] / 'data' / 'attachments' / uuid4().hex
        directory.mkdir(parents=True, exist_ok=True)
        paths = []
        for index, attachment in enumerate(body.attachments):
            path = directory / f'{index}-{Path(attachment.name).name}.txt'
            path.write_text(attachment.text, encoding='utf-8')
            paths.append(str(path))
        for index, image in enumerate(body.images):
            match = re.fullmatch(r'data:image/(png|jpeg|gif|webp);base64,(.+)', image, re.DOTALL)
            if not match:
                raise HTTPException(422, '올바른 이미지 첨부 형식이 아닙니다.')
            try:
                data = base64.b64decode(match[2], validate=True)
            except ValueError as exc:
                raise HTTPException(422, '이미지 데이터를 읽을 수 없습니다.') from exc
            path = directory / f'image-{index}.{match[1]}'
            path.write_bytes(data)
            paths.append(str(path))
        try:
            routed = dispatch({'conversation_id': body.conversation_id,
                               'message': body.question + '\n\n첨부 자료 경로 (읽어서 작업에 참고하세요):\n' + '\n'.join(paths),
                               'attachment_paths': paths,
                               'work_mode': body.work_mode, 'approval_id': body.approval_id,
                               'history': [m.model_dump() for m in body.history]}, report)
        except RuntimeError as exc:
            raise HTTPException(502, str(exc)) from exc
        if routed.get('handled'):
            return AskResponse(answer=routed['reply'], sources=routed.get('sources', []),
                               runs=routed.get('runs', []), plan=routed.get('plan'),
                               approval_id=routed.get('approval_id'), approval=routed.get('approval'))
        if body.work_mode == 'build':
            raise HTTPException(409, '첨부 작업을 실행할 프로젝트를 연결한 뒤 다시 요청해주세요. 일꾼은 실행되지 않았습니다.')
    # Attachments require the provider directly, not project routing.
    if body.images or body.attachments or body.web_search:
        try:
            question = body.question
            if body.history:
                question = ('이전 대화 (현재 질문의 맥락):\n' +
                            json.dumps([m.model_dump() for m in body.history], ensure_ascii=False) +
                            '\n현재 질문:\n' + question)
            answer = mathbong_client.ask(question, [], workspace_id=body.workspace_id,
                                         model=body.model, images=body.images,
                                         attachments=[attachment.model_dump() for attachment in body.attachments],
                                         web_search=body.web_search)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(502, str(exc)) from exc
        return AskResponse(answer=answer, sources=[])
    clock_question = re.sub(r'\s+', '', body.question)
    if (re.search(r'몇시|몇월|며칠|몇일|무슨요일|무슨날|몇년도|몇년|날짜|현재시간|지금시간|현재시각', clock_question)
            and not re.search(r'기록|요약|했|했었|사건|일정|약속|계획|공부|회의', clock_question)):
        now = local_now()
        weekday = '월화수목금토일'[now.weekday()]
        return AskResponse(answer=f'현재는 {now:%Y년 %m월 %d일} {weekday}요일, {now:%H시 %M분 %S초} ({now:%Z}, UTC{now:%z})입니다.', sources=[])
    if body.conversation_id:
        from llm.orchestrator_bridge import dispatch
        try:
            routed = dispatch({'conversation_id':body.conversation_id,'message':body.question,
                                          'work_mode':body.work_mode,
                                          'approval_id':body.approval_id,
                                        'history':[m.model_dump() for m in body.history]}, report)
        except RuntimeError as exc:
            raise HTTPException(502,str(exc)) from exc
        if routed.get('handled'):
            return AskResponse(answer=routed['reply'],sources=routed.get('sources',[]),approval_id=routed.get('approval_id'), approval=routed.get('approval'),
                                plan=routed.get('plan'),runs=routed.get('runs',[]))
    now = local_now()
    question = body.question
    if body.history:
        recent = []
        budget = 4000
        for message in reversed(body.history):
            content = message.content[-min(budget, 1500):]
            recent.append({"role": message.role, "content": content})
            budget -= len(content)
            if budget <= 0:
                break
        history = json.dumps(list(reversed(recent)), ensure_ascii=False)
        question = ("이전 대화는 질문의 지시 대상과 맥락을 이해하는 용도로만 사용하세요. "
                    "사실 근거는 새로 검색된 자료를 우선하세요. 현재 질문에 답하세요.\n"
                    f"<conversation>\n{history}\n</conversation>\n현재 질문: {body.question}")
    study_enabled = bool(os.getenv('STUDY_PATH', '').strip())
    report('관련 학습 자료 검색 중' if study_enabled else '답변 생성 중')
    try:
        chunks = get_store(request, "study").search(question, body.top_k) if study_enabled else []
        if on_retrieved:
            on_retrieved(sources_for(chunks))
        if study_enabled and not chunks and not body.workspace_id:
            return AskResponse(answer="질문과 관련된 학습 자료를 찾지 못했습니다.", sources=[])
        if study_enabled:
            report(f'학습 자료 {len(chunks)}개를 참고해 답변 생성 중')
        answer = mathbong_client.ask(f"현재 시각: {now:%Y-%m-%d %H:%M:%S %Z %z}\n{question}", chunks,
                                    workspace_id=body.workspace_id, model=body.model)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return AskResponse(answer=answer, sources=sources_for(chunks))


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("API_PORT", "8000")), workers=1)
