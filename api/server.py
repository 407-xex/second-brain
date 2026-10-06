"""순차 실행 로컬 일기 검색·분석 서버."""

import logging
import os
import sys
import json
import re
import time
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

from llm.date_intent import analyze
from storage.vector_store import VectorStore
from storage.study_store import StudyStore
from llm import mathbong_client
from storage.memory_graph import build_graph, node_id
from llm.current_time import local_now
from watcher.diary_sync import DiarySync

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
logger = logging.getLogger(__name__)
_request_lock = Lock()
_models_lock = Lock()
_models_cache = {"models": [], "expires": 0.0}


# 시작 시 검색 모델과 데이터를 한 번만 준비한다.
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.vector_store = VectorStore()
    app.state.study_store = None
    app.state.graphs = {}
    root = os.getenv("OBSIDIAN_VAULT_PATH", "").strip()
    app.state.diary_sync = None
    if root:
        app.state.diary_sync = DiarySync(app.state.vector_store, root, _request_lock,
                                        lambda: app.state.graphs.pop("diary", None))
        app.state.diary_sync.start()
    yield
    if app.state.diary_sync:
        app.state.diary_sync.stop()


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


@app.get('/conversation-project/{identifier}')
def conversation_project(identifier: str):
    from llm.orchestrator_bridge import call
    return call('/conversation-project/'+identifier)


@app.post('/conversation-project/{identifier}')
def bind_conversation_project(identifier: str, body: dict):
    from llm.orchestrator_bridge import call
    return call('/conversation-project/'+identifier,body)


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
    content: str = Field(max_length=4000)


class AskRequest(BaseModel):
    work_mode: Literal['plan','build'] = 'plan'
    approval_id: str | None = None
    conversation_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    model_config = ConfigDict(extra="forbid")
    mode: Literal["diary", "study"] = "diary"
    question: str = Field(min_length=1)
    top_k: int | None = Field(default=None, ge=1, strict=True)
    history: list[HistoryMessage] = Field(default_factory=list, max_length=12)
    workspace_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    model: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"^\S+$")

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
    answer: str
    sources: list[dict]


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


@app.get("/sync/status")
def sync_status(request: Request):
    sync = request.app.state.diary_sync
    return sync.status if sync else {"state": "disabled"}


def get_store(request, mode):
    if mode == "diary":
        return request.app.state.vector_store
    if request.app.state.study_store is None:
        path = os.getenv("STUDY_PATH", "").strip()
        if not path:
            raise ValueError(".env에 STUDY_PATH를 지정하세요.")
        request.app.state.study_store = StudyStore(path, request.app.state.vector_store)
    return request.app.state.study_store


@app.get("/graph")
def graph(request: Request, mode: Literal["diary", "study", "projects"] = "diary"):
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
    if body.conversation_id:
        from llm.orchestrator_bridge import dispatch
        try:
            routed = dispatch({'conversation_id':body.conversation_id,'message':body.question,
                                        'work_mode':body.work_mode,'approval_id':body.approval_id,
                                        'history':[m.model_dump() for m in body.history]}, report)
        except RuntimeError as exc:
            raise HTTPException(502,str(exc)) from exc
        if routed.get('handled'):
            return AskResponse(answer=routed['reply'],sources=routed.get('sources',[]),approval_id=routed.get('approval_id'),
                               plan=routed.get('plan'),runs=routed.get('runs',[]))
    now = local_now()
    clock_question = re.sub(r"\s+", "", body.question)
    if (re.search(r"몇시|몇월|며칠|몇일|무슨요일|무슨날|몇년도|몇년|날짜|현재시간|지금시간|현재시각", clock_question)
            and not re.search(r"일기|기록|요약|했|했었|사건|일정|약속|계획|공부|회의", clock_question)):
        weekday = "월화수목금토일"[now.weekday()]
        return AskResponse(answer=f"현재는 {now:%Y년 %m월 %d일} {weekday}요일, {now:%H시 %M분 %S초} ({now:%Z}, UTC{now:%z})입니다.", sources=[])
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
    if body.mode == "study":
        report('관련 학습 자료 검색 중')
        try:
            chunks = ([] if body.workspace_id and not os.getenv("STUDY_PATH", "").strip()
                      else get_store(request, "study").search(question, body.top_k))
            if on_retrieved:
                on_retrieved(sources_for(chunks))
            if not chunks and not body.workspace_id:
                return AskResponse(answer="질문과 관련된 학습 자료를 찾지 못했습니다.", sources=[])
            report(f'학습 자료 {len(chunks)}개를 참고해 답변 생성 중')
            answer = mathbong_client.ask(f"현재 시각: {now:%Y-%m-%d %H:%M:%S %Z %z}\n{question}", chunks,
                                        workspace_id=body.workspace_id, model=body.model)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return AskResponse(answer=answer, sources=sources_for(chunks))
    store = request.app.state.vector_store
    try:
        # Explicit dates in the new question take precedence over historical dates.
        date_question = body.question if re.search(
            r"오늘|어제|그저께|내일|모레|이번|지난|다음|\d.*(?:년|월|일)|\d{4}-\d{2}-\d{2}",
            body.question) else question
        report('질문과 검색 날짜 범위 분석 중')
        intent = analyze(date_question, now, [c["date"] for c in store.chunks if c.get("date")], model=body.model)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if intent.clarification:
        return AskResponse(answer=intent.clarification, sources=[])
    start = intent.start_date.isoformat() if intent.start_date else None
    end = intent.end_date.isoformat() if intent.end_date else None
    date_range = f"{start} ~ {end}" if start else ""
    logger.info("날짜 검색 범위: %s", date_range or "전체")
    try:
        report('관련 일기와 키워드 검색 중')
        chunks = store.search(intent.query.strip() or body.question, body.top_k, start, end)
    except Exception as exc:
        logger.exception("벡터 검색 실패")
        raise HTTPException(status_code=500, detail="일기 검색 중 오류가 발생했습니다.") from exc
    if on_retrieved:
        on_retrieved(sources_for(chunks))
    if not chunks and not body.workspace_id:
        return AskResponse(answer=f"{date_range or '검색 조건'}에 해당하는 일기 기록이 없습니다.", sources=[])
    try:
        report(f'일기 자료 {len(chunks)}개를 참고해 답변 생성 중')
        answer = mathbong_client.ask(
            f"현재 시각: {now:%Y-%m-%d %H:%M:%S %Z %z}\n검색 날짜 범위: {date_range or '전체'}\n{question}",
            chunks, mode="diary", workspace_id=body.workspace_id, model=body.model)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return AskResponse(answer=answer, sources=sources_for(chunks))


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("API_PORT", "8000")), workers=1)
