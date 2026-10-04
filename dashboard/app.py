"""Streamlit chat interface for the diary API."""

import json
import os
import socket
from html import escape
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import streamlit as st
from dotenv import load_dotenv
from graph_view import render_graph
from conversations import Conversations
from request_queue import RequestQueue

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
API_PORT = int(os.getenv("API_PORT", "8000"))
DASHBOARD_PORT = int(os.getenv("DASHBOARD_PORT", "8501"))
API_BASE_URL = f"http://localhost:{API_PORT}"
CONNECTION_ERROR = "⚠️ API 서버에 연결할 수 없습니다. api/server.py가 실행 중인지 확인하세요."


def check_health() -> bool:
    """Check the API once per browser session."""
    try:
        with urlopen(f"{API_BASE_URL}/health", timeout=3) as response:
            return json.load(response).get("status") == "ok"
    except (OSError, ValueError, AttributeError):
        return False


@st.cache_data(ttl=60, show_spinner=False)
def load_graph(mode: str) -> dict:
    with urlopen(f"{API_BASE_URL}/graph?mode={mode}", timeout=300) as response:
        return json.load(response)


@st.cache_data(ttl=600, show_spinner="사용 가능한 모델을 불러오는 중입니다. 처음에는 약 1분 걸릴 수 있어요.")
def load_models(refresh: bool = False) -> dict:
    try:
        with urlopen(f"{API_BASE_URL}/models?refresh={'true' if refresh else 'false'}", timeout=150) as response:
            return json.load(response)
    except (OSError, ValueError):
        default = os.getenv("MATHBONG_DEFAULT_MODEL", "bssm-codex-gpt-5.5")
        return {"models": [], "default": default,
                "warning": "모델 목록에 연결할 수 없습니다. 목록을 새로고침해 주세요."}


def ask_api(question: str, mode: str = "diary", on_retrieved=None, history=(), workspace_id=None, model=None, conversation_id=None, work_mode='discuss', approval_id=None) -> dict:
    """Return an assistant message, including recoverable API errors."""
    request = Request(
        f"{API_BASE_URL}/ask/stream",
        data=json.dumps({"question": question, "mode": mode, "workspace_id": workspace_id, "model": model, "conversation_id":conversation_id,
                         "work_mode":work_mode,"approval_id":approval_id,
                         "history": [{"role": m["role"], "content": m["content"][:4000]}
                                     for m in history if not m.get("error")][-12:]}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=3600 if workspace_id or conversation_id else 300) as response:
            payload = None
            for line in response:
                event = json.loads(line)
                if event.get("type") == "retrieved" and on_retrieved:
                    on_retrieved(event["sources"])
                elif event.get("type") == "answer":
                    payload = event
                elif event.get("type") == "error":
                    return {"role": "assistant", "content": f"⚠️ {event.get('detail', '답변 생성 실패')}",
                            "sources": [], "error": True}
        if not isinstance(payload, dict) or not isinstance(payload.get("answer"), str):
            raise ValueError("Invalid answer")
        sources = payload.get("sources", [])
        if not isinstance(sources, list) or not all(isinstance(item, dict) for item in sources):
            raise ValueError("Invalid sources")
        return {"role": "assistant", "content": payload["answer"], "sources": sources, "approval_id":payload.get('approval_id')}
    except HTTPError as error:
        if error.code == 422:
            message = "⚠️ 질문을 확인하세요. 공백뿐인 질문은 보낼 수 없습니다."
        elif error.code in (408, 504):
            message = "⚠️ 응답 시간이 초과됐습니다. 잠시 후 다시 시도하세요."
        else:
            message = f"⚠️ API 서버 오류 (HTTP {error.code}). 잠시 후 다시 시도하세요."
            try:
                detail = json.load(error).get("detail")
                if isinstance(detail, str):
                    message = f"⚠️ {detail}"
            except (ValueError, OSError):
                pass
        error.close()
    except (TimeoutError, socket.timeout):
        message = "⚠️ 응답 시간이 초과됐습니다. 잠시 후 다시 시도하세요."
    except URLError as error:
        message = ("⚠️ 응답 시간이 초과됐습니다. 잠시 후 다시 시도하세요."
                   if isinstance(error.reason, TimeoutError) else CONNECTION_ERROR)
    except OSError:
        message = CONNECTION_ERROR
    except (ValueError, TypeError):
        message = "⚠️ API 응답 형식이 올바르지 않습니다. 서버를 확인하세요."
    return {"role": "assistant", "content": message, "sources": [], "error": True}


def render_message(message: dict) -> None:
    """Render an answer and its optional source previews."""
    with st.chat_message(message["role"], avatar=":material/person:" if message["role"] == "user" else ":material/auto_awesome:"):
        st.markdown(message["content"])
        if message.get("sources"):
            with st.expander(f"참고한 자료 {len(message['sources'])}개", icon=":material/library_books:"):
                for index, source in enumerate(message["sources"], 1):
                    identifier = source.get("file") or source.get("filename") or source.get("id") or f"출처 {index}"
                    st.write(f"{index}. {identifier}")
                    st.caption(f"날짜: {source.get('date') or '날짜 미상'}")
                    score = source.get("score")
                    if isinstance(score, (int, float)):
                        st.caption(f"유사도: {score:.3f}")
                    text = source.get("text")
                    st.text(text[:200] + ("..." if len(text) > 200 else "")
                            if isinstance(text, str) else "본문 미리보기가 제공되지 않았습니다.")
                    if index < len(message["sources"]):
                        st.divider()


st.set_page_config(page_title="Second Brain", page_icon=":material/neurology:", layout="wide")
st.markdown(f"<style>{Path(__file__).with_name('styles.css').read_text(encoding='utf-8')}</style>",
            unsafe_allow_html=True)

if "messages" not in st.session_state:
    st.session_state.messages = []
if "api_connected" not in st.session_state:
    st.session_state.api_connected = check_health()
conversations = Conversations()
if "request_queue" not in st.session_state:
    st.session_state.request_queue = RequestQueue()
pending = st.session_state.get("pending_request")
if pending is not None and pending.done():
    pending.result()
    del st.session_state.pending_request
    pending = None
busy = pending is not None


@st.fragment(run_every="1s")
def request_status():
    future = st.session_state.get("pending_request")
    if future is not None:
        if future.done():
            st.rerun(scope="app")
        st.info("답변 작성 중입니다. 화면을 전환해도 원래 대화에 저장됩니다. 그래프는 완료 후 불러옵니다.")


request_status()


@st.fragment(run_every="1s")
def live_clock():
    now = datetime.now().astimezone()
    weekday = "월화수목금토일"[now.weekday()]
    st.caption(f"{now:%Y.%m.%d} ({weekday}) · {now:%H:%M:%S} {now:%Z}")


if not st.session_state.get("conversations_migrated"):
    for old_mode, old_messages in st.session_state.get("histories", {"diary": st.session_state.messages}).items():
        if old_messages:
            conversations.create(old_mode, old_messages)
    st.session_state.conversations_migrated = True

with st.sidebar:
    st.markdown('<div class="brand"><span class="brand-mark">s.</span> Second Brain</div>'
                '<div class="brand-caption">YOUR PERSONAL KNOWLEDGE SPACE</div>', unsafe_allow_html=True)

if st.session_state.pop("open_chat", False):
    st.session_state.active_view = "대화"
if st.session_state.pop("refresh_models", False):
    load_models.clear()
    catalog = load_models(refresh=True)
else:
    catalog = load_models()
model_ids = list(dict.fromkeys(catalog["models"]))
if catalog["default"] in model_ids:
    model_ids.remove(catalog["default"])
    model_ids.insert(0, catalog["default"])
if st.session_state.get("selected_model") not in model_ids:
    st.session_state["selected_model"] = model_ids[0] if model_ids else None
with st.container(key="toolbar"):
    navigation, selector, tools = st.columns([1, 1.25, 0.16], gap="small", vertical_alignment="center")
    with navigation:
        with st.container(key="view_navigation"):
            active_view = st.radio("화면 선택", ["대화", "그래프"], horizontal=True,
                                   key="active_view", label_visibility="collapsed")
    with selector:
        selected_model = st.selectbox("답변 모델", model_ids, key="selected_model",
                                      disabled=not model_ids, placeholder="사용 가능한 모델 없음",
                                      label_visibility="collapsed",
                                      help=f"답변에 사용할 모델 · 사용 가능한 모델 {len(model_ids)}개")
        valid_model = selected_model in model_ids
    with tools:
        if st.button("", icon=":material/refresh:", help="모델 목록 새로고침",
                     key="refresh_model_list", use_container_width=True):
            st.session_state.refresh_models = True
            st.rerun()
if catalog.get("warning"):
    st.caption(catalog["warning"])
show_graph = active_view == "그래프"

with st.sidebar:
    mode = st.selectbox("검색할 자료", ["diary", "study"],
                        format_func=lambda value: "일기" if value == "diary" else "학습 자료",
                        help="자료 종류와 관계없이 상단에서 선택한 모델이 답변합니다.")
    if st.button("새 대화", icon=":material/add:", use_container_width=True, type="primary", disabled=busy):
        st.session_state[f"conversation_{mode}"] = conversations.create(mode)
        st.session_state.open_chat = True
        st.rerun()
    saved = conversations.list(mode)
    current_id = st.session_state.get(f"conversation_{mode}")
    if current_id not in [item["id"] for item in saved]:
        current_id = saved[0]["id"] if saved else conversations.create(mode)
        st.session_state[f"conversation_{mode}"] = current_id
        saved = conversations.list(mode)
    st.markdown('<div class="section-label">최근 대화</div>', unsafe_allow_html=True)
    for item in saved:
        select, delete = st.columns([5, 1])
        if select.button(item["title"], key="open_" + item["id"],
                         type="primary" if item["id"] == current_id else "secondary",
                         use_container_width=True):
            st.session_state[f"conversation_{mode}"] = item["id"]
            st.session_state.open_chat = True
            st.rerun()
        with delete.popover(":material/more_horiz:", help="대화 관리"):
            st.caption(item["title"])
            if st.button("대화 삭제", key="delete_" + item["id"], icon=":material/delete:", disabled=busy):
                conversations.delete(item["id"])
                st.rerun()
    st.session_state.messages = conversations.load(current_id)["messages"]
    st.divider()
    with st.expander("작업 설정", icon=":material/tune:"):
        work_mode = st.radio('작업 모드',['discuss','execute'],format_func=lambda v:'대화만 하기' if v=='discuss' else 'OpenCode 실행 (변경 전 승인)',key='work_mode_'+current_id,disabled=busy)
        def project_api(path, body=None):
            req = Request(API_BASE_URL+path,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
            with urlopen(req,timeout=30) as response:
                return json.load(response)
        try:
            projects = project_api('/projects')
            binding = project_api('/conversation-project/'+current_id)
            names = [None]+[p['name'] for p in projects]
            if st.session_state.pop('refresh_binding_'+current_id,False):
                st.session_state.pop('bound_'+current_id,None)
            selected = st.selectbox('이 대화의 프로젝트',names,index=names.index(binding['project']) if binding['project'] in names else 0,format_func=lambda v:v or '선택 안 함',key='bound_'+current_id,disabled=busy)
            if selected != binding['project']:
                project_api('/conversation-project/'+current_id,{'project':selected})
        except (OSError,ValueError):
            st.warning('프로젝트 연결 상태를 불러오지 못했습니다.')
        st.caption("제작·수정 요청은 자동으로 OpenCode에 전달합니다. 평소 대화창에서 요청하세요.")
        with st.form('project_folder'):
            st.caption('버튼을 누르면 Finder 창이 열립니다. 작업할 폴더를 선택하면 파일 분석을 시작합니다.')
            register = st.form_submit_button('Finder에서 폴더 선택 · 파일 분석',disabled=busy)
        if register:
            try:
                req = Request(f'{API_BASE_URL}/projects/select-folder',data=json.dumps(
                    {}).encode(),headers={'Content-Type':'application/json'})
                with st.spinner('Finder에서 폴더를 선택한 뒤 파일을 분석하고 있습니다.'), urlopen(req,timeout=3600) as response:
                    result = json.load(response)
                st.success(f"폴더 연결 완료 · {result['analyzed']}개 파일 분석")
                project_api('/conversation-project/'+current_id,{'project':result['project_name']})
                st.session_state['refresh_binding_'+current_id] = True
                load_graph.clear()
                st.caption(result.get('path',''))
                with st.expander('파일별 분석 결과'):
                    for item in result['files']:
                        st.write(item['path'])
                        st.caption(item['summary'])
            except HTTPError as error:
                try:
                    detail = json.load(error).get('detail')
                    st.error(detail if isinstance(detail,str) else '프로젝트 이름은 영문 소문자·숫자·하이픈·밑줄로 1~64자 입력해주세요.')
                except (OSError,ValueError):
                    st.error(f'폴더 등록 서버 오류 (HTTP {error.code})')
                finally:
                    error.close()
            except (OSError,ValueError):
                st.error('폴더 등록에 실패했습니다. 경로와 개발 백엔드 상태를 확인해주세요.')
    st.caption("● API 연결됨" if st.session_state.api_connected else "○ API 연결 안됨")
    live_clock()

graph_data = {"nodes": [], "edges": []}
graph_slot = None
if show_graph and not busy:
    graph_mode = st.radio('그래프 자료', [mode,'projects'], horizontal=True,
                          format_func=lambda value:'프로젝트 · 파일 · 키워드' if value=='projects' else '내 기록')
    with st.container(key="memory_panel"):
        st.caption("MEMORY MAP · 내 자료의 연결")
        graph_slot = st.empty()
    try:
        with st.spinner("기억의 연결을 불러오는 중..."):
            graph_data = load_graph(graph_mode)
    except (OSError, ValueError):
        graph_data = {"nodes": [], "edges": []}
        st.warning("기억 지도를 불러오지 못했습니다. API 연결을 확인하고 새로고침해 주세요.")


def update_graph(sources=(), phase="idle"):
    if graph_slot is None:
        return
    with graph_slot.container():
        render_graph(graph_data, sources, phase)


previous = next((m for m in reversed(st.session_state.messages) if m["role"] == "assistant"), None)
update_graph(previous.get("sources", []) if previous else [],
             "error" if previous and previous.get("error") else "done" if previous else "idle")

if show_graph:
    st.caption("현재 대화에서 참고한 자료가 그래프에 강조됩니다. 상단의 대화를 선택하면 이어서 질문할 수 있어요.")
    if st.button("그래프 새로고침", icon=":material/refresh:"):
        load_graph.clear()
        st.rerun()
    st.stop()

suggestion = None
if not st.session_state.messages:
    label = "일기" if mode == "diary" else "학습 자료"
    st.markdown('<div class="welcome"><div class="welcome-symbol">✳</div>'
                '<div class="eyebrow">A LITTLE CLARITY, EVERY DAY</div>'
                '<h1>생각을 꺼내는 공간.</h1>'
                f'<p>나의 {label}를 바탕으로, 흩어진 생각을 함께 정리해 보세요.</p></div>',
                unsafe_allow_html=True)
    prompts = ([('하루 돌아보기', '최근 일기를 요약해줘.'),
                ('생각 연결하기', '최근 일기에서 반복되는 고민을 찾아줘.'),
                ('작은 발견', '최근 기록에서 내가 잘한 일을 찾아줘.')]
               if mode == "diary" else
               [('핵심 정리', '학습 자료의 핵심 내용을 요약해줘.'),
                ('쉽게 이해하기', '학습 자료의 주요 개념을 예시와 함께 설명해줘.'),
                ('스스로 점검', '학습 자료를 바탕으로 복습 질문 5개를 만들어줘.')])
    with st.container(key="suggestions"):
        for column, (title, prompt) in zip(st.columns(3), prompts):
            with column:
                if st.button(f"{title} ↗", help=prompt, use_container_width=True, disabled=busy or not valid_model):
                    suggestion = prompt
                st.caption(prompt)
else:
    title = conversations.load(current_id)["title"]
    st.markdown(f'<div class="conversation-title">{escape(title)}</div>', unsafe_allow_html=True)

chat_scroll = st.container(border=False, key="chat_scroll")
with chat_scroll:
    for message in st.session_state.messages:
        render_message(message)

approval_id = None
approved_question = None
if st.session_state.messages and st.session_state.messages[-1].get('approval_id'):
    last = st.session_state.messages[-1]
    st.caption('표시된 작업 계획과 같은 범위의 자동 보완 1회까지 실행합니다.')
    if st.button('작업 승인 · OpenCode 실행',disabled=busy or work_mode!='execute'):
        approval_id = last['approval_id']
        approved_question = '표시된 작업 계획을 승인합니다.'
question = st.chat_input("내 자료에 물어보거나, 프로젝트 수정을 요청하세요…",
                         disabled=busy or not valid_model) or suggestion or approved_question
if question:
    if show_graph:
        try:
            load_graph.clear()
            graph_data = load_graph(mode)
        except (OSError, ValueError):
            pass
    history = list(st.session_state.messages)
    user_message = {"role": "user", "content": question}
    st.session_state.messages.append(user_message)
    conversations.save(current_id, st.session_state.messages)
    from functools import partial
    request = partial(ask_api, question.strip(), mode, history=history,
                      conversation_id=current_id, model=selected_model,work_mode=work_mode,approval_id=approval_id)
    st.session_state.pending_request = st.session_state.request_queue.submit(
        conversations, current_id, list(st.session_state.messages), request)
    st.rerun()
