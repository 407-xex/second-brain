"""Streamlit chat interface for the knowledge API."""

import json
import os
import socket
import sys
from html import escape
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import streamlit as st
from dotenv import load_dotenv
from conversations import Conversations, set_approval_outcome
from request_queue import RequestQueue
from progress import Progress

# Streamlit adds dashboard/ to sys.path, but shared modules live at the project root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from llm.attachments import prepare_uploads

load_dotenv(PROJECT_ROOT / ".env")
API_PORT = int(os.getenv("API_PORT", "8000"))
DASHBOARD_PORT = int(os.getenv("DASHBOARD_PORT", "8501"))
API_BASE_URL = f"http://localhost:{API_PORT}"
CONNECTION_ERROR = "⚠️ API 서버에 연결할 수 없습니다. api/server.py가 실행 중인지 확인하세요."


def project_api(path, body=None, timeout=30):
    req = Request(API_BASE_URL+path, data=json.dumps(body).encode() if body is not None else None,
                  headers={'Content-Type':'application/json'})
    with urlopen(req, timeout=timeout) as response:
        return json.load(response)


def save_projects(conversation_id, names):
    names = list(dict.fromkeys(names))
    path = '/conversation-project/'+conversation_id
    current = project_api(path)
    if 'projects' not in current:
        raise ValueError('다중 프로젝트 기능을 적용하려면 내부 오케스트레이터를 재시작해주세요.')
    result = project_api(path, {'projects':names})
    if result.get('projects') != names:
        raise ValueError('프로젝트 연결이 저장되지 않았습니다. 다시 시도해주세요.')
    st.session_state['project_notice_'+conversation_id] = '프로젝트 연결을 저장했습니다.'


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


def ask_api(question: str, mode: str = "study", on_retrieved=None, history=(), workspace_id=None, model=None, conversation_id=None, work_mode='plan', approval_id=None, progress=None, images=(), attachments=()) -> dict:
    """Return an assistant message, including recoverable API errors."""
    request = Request(
        f"{API_BASE_URL}/ask/stream",
        data=json.dumps({"question": question, "mode": mode, "workspace_id": workspace_id, "model": model, "conversation_id":conversation_id,
                          "work_mode":work_mode,"approval_id":approval_id,
                         "images": list(images), "attachments": list(attachments),
                         "history": [{"role": m["role"], "content": (m["content"] if len(m["content"]) <= 12000 else
                                     m["content"][:6000] + '\n[중간 내용 생략]\n' + m["content"][-5980:])}
                                     for m in history if not m.get("error")][-12:]}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=3600 if workspace_id or conversation_id else 300) as response:
            payload = None
            for line in response:
                event = json.loads(line)
                if event.get('type') == 'status' and progress:
                    progress.update(event['message'])
                if event.get("type") == "retrieved" and on_retrieved:
                    on_retrieved(event["sources"])
                elif event.get("type") == "answer":
                    payload = event
                elif event.get("type") == "error":
                    return {"role": "assistant", "content": f"⚠️ {event.get('detail', '답변 생성 실패')}",
                            "sources": [], "error": True,'usage':event.get('usage')}
        if not isinstance(payload, dict) or not isinstance(payload.get("answer"), str):
            raise ValueError("Invalid answer")
        sources = payload.get("sources", [])
        if not isinstance(sources, list) or not all(isinstance(item, dict) for item in sources):
            raise ValueError("Invalid sources")
        return {"role": "assistant", "content": payload["answer"], "sources": sources, "approval_id":payload.get('approval_id'),
                'approval':payload.get('approval'),'plan':payload.get('plan'),'runs':payload.get('runs',[]),
                'generated_image': payload.get('generated_image'), 'usage':payload.get('usage')}
    except HTTPError as error:
        if error.code == 422:
            message = "⚠️ 요청 형식이 서버와 맞지 않습니다. 서버를 최신 코드로 재시작해주세요."
            try:
                detail = json.load(error).get('detail')
                if isinstance(detail, list):
                    issues = ['.'.join(str(part) for part in item.get('loc', [])[1:])+': '+
                              str(item.get('msg', '유효하지 않은 값'))
                              for item in detail if isinstance(item, dict)]
                    if issues:
                        message += '\n\n'+'\n'.join(issues)
                elif isinstance(detail, str):
                    message = '⚠️ '+detail
            except (ValueError, OSError):
                pass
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


def render_message(message: dict, conversation_id: str | None = None) -> None:
    """Render an answer and its optional source previews."""
    with st.chat_message(message["role"], avatar=":material/person:" if message["role"] == "user" else ":material/auto_awesome:"):
        st.markdown(message["content"])
        generated = message.get('generated_image')
        if isinstance(generated, dict) and isinstance(generated.get('path'), str):
            try:
                st.image(generated['path'], caption=f"생성 비율: {generated.get('aspect_ratio', '알 수 없음')}")
                st.caption(f"로컬 저장: {generated['path']}")
            except (OSError, ValueError):
                st.warning('생성 이미지를 로컬 경로에서 찾지 못했습니다.')
        if message.get('attachments'):
            st.caption('첨부: '+', '.join(message['attachments']))
        runs = message.get('runs', [])
        sources = message.get('sources', [])

        # Give the plan the primary width; Streamlit stacks these columns on narrow screens.
        if message.get('plan') and runs:
            plan_column, runs_column = st.columns([5, 2], vertical_alignment='center')
            with plan_column:
                if message.get('plan'):
                    with st.expander('처음 세운 작업 계획'):
                        st.markdown(message['plan'])
            with runs_column:
                for index, run in enumerate(runs, 1):
                    st.caption(f"실행 {index} · 상태: {run.get('status')} · 종료 코드: {run.get('returncode', '없음')}")
        elif message.get('plan'):
            with st.expander('처음 세운 작업 계획'):
                st.markdown(message['plan'])
        elif runs:
            for index, run in enumerate(runs, 1):
                st.caption(f"실행 {index} · 상태: {run.get('status')} · 종료 코드: {run.get('returncode', '없음')}")
        approval = message.get('approval')
        outcome = message.get('approval_outcome')
        if outcome == 'allowed':
            st.success('허용됨: 이 계획의 실행을 요청했습니다.')
        elif outcome == 'declined':
            st.error('실행하지 않음: 이 계획을 취소했습니다.')
        if (isinstance(approval, dict) and isinstance(approval.get('id'), str)
                and outcome not in ('allowed', 'declined')
                and approval['id'] not in st.session_state.get('declined_plan_approvals', [])
                and approval['id'] not in st.session_state.get('invalidated_plan_approvals', [])):
            allow, decline = st.columns(2)
            if allow.button('허용', key='allow_plan_'+approval['id'], disabled=busy):
                set_approval_outcome(st.session_state.messages, approval['id'], 'allowed')
                conversations.save(conversation_id, st.session_state.messages)
                st.session_state.pending_plan_approval = approval['id']
                st.rerun()
            if decline.button('실행하지 않음', key='decline_plan_'+approval['id'], disabled=busy):
                set_approval_outcome(st.session_state.messages, approval['id'], 'declined')
                st.session_state.declined_plan_approvals = [*st.session_state.get('declined_plan_approvals', []), approval['id']]
                conversations.save(conversation_id, st.session_state.messages)
                if conversation_id:
                    try:
                        project_api('/conversation-approvals/'+conversation_id+'/decline',
                                    {'approval_id': approval['id']}, timeout=3)
                    except (OSError, ValueError, HTTPError):
                        pass
                st.rerun()
        changed_files = []
        logs = []
        if runs:
            for index, run in enumerate(runs, 1):
                changed = run.get('files', {})
                for field, label in [('created', '생성'), ('modified', '수정'), ('deleted', '삭제')]:
                    if changed.get(field):
                        changed_files.append(label + ': ' + ', '.join(changed[field]))
                logs.append(f"실행 {index}\n로그 경로: {run.get('log_path','없음')}\n{run.get('output','')}")
        if sources:
            # Keep file changes, the log action, and sources in one responsive group.
            files_column, log_column, sources_column = st.columns([3, 1.4, 2.1], gap='small', vertical_alignment='center')
            with files_column:
                for changed_file in changed_files:
                    st.caption(changed_file)
            with log_column:
                if runs:
                    from log_copy import copy_log
                    copy_log('\n\n'.join(logs))
            with sources_column:
                with st.expander(f"참고한 자료 {len(sources)}개", icon=":material/library_books:"):
                    for index, source in enumerate(sources, 1):
                        identifier = source.get("file") or source.get("filename") or source.get("id") or f"출처 {index}"
                        st.write(f"{index}. {identifier}")
                        st.caption(f"날짜: {source.get('date') or '날짜 미상'}")
                        score = source.get("score")
                        if isinstance(score, (int, float)):
                            st.caption(f"유사도: {score:.3f}")
                        text = source.get("text")
                        st.text(text[:200] + ("..." if len(text) > 200 else "")
                                if isinstance(text, str) else "본문 미리보기가 제공되지 않았습니다.")
                        if index < len(sources):
                            st.divider()
        elif runs:
            files_column, log_column = st.columns([3, 1.4], gap='small', vertical_alignment='center')
            with files_column:
                for changed_file in changed_files:
                    st.caption(changed_file)
            with log_column:
                from log_copy import copy_log
                copy_log('\n\n'.join(logs))


st.set_page_config(page_title="Second Brain", page_icon=":material/neurology:", layout="wide")
st.markdown(f"<style>{Path(__file__).with_name('styles.css').read_text(encoding='utf-8')}</style>",
            unsafe_allow_html=True)

if "messages" not in st.session_state:
    st.session_state.messages = []
if "invalidated_plan_approvals" not in st.session_state:
    st.session_state.invalidated_plan_approvals = []
if "api_connected" not in st.session_state:
    st.session_state.api_connected = check_health()
conversations = Conversations()
if st.query_params.get('view') == 'graph':
    from graph_window import show_graph_window
    show_graph_window(conversations, st.query_params.get('conversation', ''), load_graph)
    st.stop()
if "request_queue" not in st.session_state:
    st.session_state.request_queue = RequestQueue()
pending = st.session_state.get("pending_request")
if pending is not None and pending.done():
    pending.result()
    del st.session_state.pending_request
    st.session_state.pop('pending_conversation', None)
    pending = None
busy = pending is not None


@st.fragment(run_every="1s")
def request_status(conversation_id=None):
    future = st.session_state.get("pending_request")
    if future is not None:
        if future.done():
            st.rerun(scope="app")
        own = st.session_state.get('pending_conversation') == conversation_id
        label = '답변을 작성하고 있어요' if own else '이전 대화의 답변을 작성하고 있어요'
        with st.chat_message('assistant', avatar=':material/auto_awesome:'):
            loading_column, _ = st.columns([3, 5], vertical_alignment='center')
            with loading_column:
                st.markdown(f'<div class="answer-loading" role="status" aria-live="polite">'
                            f'<span class="answer-dots" aria-hidden="true"><i></i><i></i><i></i></span>'
                            f'<span>{label}</span></div>', unsafe_allow_html=True)
            progress = st.session_state.get('request_progress')
            if progress:
                elapsed, steps = progress.snapshot()
                with st.container(key='progress_status'):
                    # The wider left column keeps the control aligned with the message content.
                    progress_column, status_column = st.columns(
                        [6.8, 5], gap='large', vertical_alignment='center')
                    with progress_column:
                        with st.expander('진행 상황 열기', expanded=False):
                            for seconds, message in steps:
                                st.text(f'{seconds:>4}초  {message}')
                            st.caption('실제 처리 단계입니다. 모델의 비공개 내부 추론을 표시하는 것은 아닙니다.')
                    with status_column:
                        st.caption(f"{steps[-1][1]} · {elapsed}초 경과")
            stop_column, notice_column = st.columns([2, 5], vertical_alignment='center')
            with stop_column:
                stop_requested = st.button('답변 중지', icon=':material/stop_circle:', key='stop_pending_answer')
            with notice_column:
                st.caption('중지는 답변 수신·저장을 취소합니다. 이미 전송된 API 호출이나 실행 중인 OpenCode 작업은 계속될 수 있습니다.')
            if stop_requested:
                if st.session_state.request_queue.cancel():
                    target = st.session_state.get('pending_conversation')
                    saved = conversations.load(target) if target else None
                    if saved:
                        conversations.save(target, [*saved['messages'], {
                            'role':'assistant','content':'답변 수신을 중지했습니다. 요청을 수정해서 다시 보내세요.',
                            'sources':[], 'error':True}])
                    st.session_state.pop('pending_request',None)
                    st.session_state.pop('pending_conversation',None)
                st.rerun(scope='app')


@st.fragment(run_every="1s")
def live_clock():
    now = datetime.now().astimezone()
    weekday = "월화수목금토일"[now.weekday()]
    st.caption(f"{now:%Y.%m.%d} ({weekday}) · {now:%H:%M:%S} {now:%Z}")


with st.sidebar:
    st.markdown('<div class="brand"><span class="brand-mark">s.</span> Second Brain</div>'
                '<div class="brand-caption">YOUR PERSONAL KNOWLEDGE SPACE</div>', unsafe_allow_html=True)

if st.session_state.pop("open_chat", False):
    st.session_state.active_view = "대화"
if st.session_state.pop('open_project_graph', False):
    st.session_state.active_view = '그래프'
    st.session_state.graph_dataset = 'projects'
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
selected_model = st.session_state.get("selected_model")
valid_model = selected_model in model_ids

def delete_conversation(identifier, mode):
    conversations.delete(identifier)
    if st.session_state.get(f'conversation_{mode}') == identifier:
        remaining = conversations.list(mode)
        st.session_state[f'conversation_{mode}'] = remaining[0]['id'] if remaining else None
        st.session_state.messages = []
    st.session_state.pop('checked_project_selection', None)
    for prefix in ('project_notice_', 'project_refresh_error_', 'prompt_mode_'):
        st.session_state.pop(prefix+identifier, None)


with st.sidebar:
    mode = "study"
    if st.button("새 대화", icon=":material/add:", use_container_width=True, type="primary", disabled=busy):
        st.session_state[f"conversation_{mode}"] = conversations.create(mode)
        st.session_state.open_chat = True
        st.rerun()
    saved = conversations.list(mode)
    current_id = st.session_state.get(f"conversation_{mode}")
    if current_id not in [item["id"] for item in saved]:
        current_id = saved[0]["id"] if saved else None
        st.session_state[f"conversation_{mode}"] = current_id
        saved = conversations.list(mode)
    if current_id:
        st.link_button('그래프 열기 ↗', f'?view=graph&conversation={current_id}',
                       icon=':material/account_tree:', use_container_width=True,
                       help='이 대화와 동기화되는 기억 그래프를 엽니다.')
    st.markdown('<div class="section-label">최근 대화</div>', unsafe_allow_html=True)
    for item in saved:
        select, delete = st.columns([5, 1])
        if select.button(item["title"], key="open_" + item["id"],
                         type="primary" if item["id"] == current_id else "secondary",
                         use_container_width=True):
            st.session_state[f"conversation_{mode}"] = item["id"]
            st.session_state.pop('checked_project_selection', None)
            st.session_state.open_chat = True
            st.rerun()
        delete.button('', key='delete_'+item['id'], icon=':material/delete:', help='대화 삭제',
                      disabled=busy, on_click=delete_conversation, args=(item['id'], mode))
    current_conversation = conversations.load(current_id) if current_id else None
    st.session_state.messages = current_conversation['messages'] if current_conversation else []
    st.divider()
    st.markdown('### 저장된 폴더')
    try:
        saved_projects = project_api('/projects')
        if not saved_projects:
            st.caption('아직 저장된 폴더가 없습니다. 대화창에서 프로젝트를 추가해주세요.')
        if saved_projects:
            from folder_network import folder_network
            choice = folder_network(saved_projects,key='saved_folder_network',disabled=busy)
            if choice and not busy:
                chosen = next((p for p in saved_projects if p['name']==choice.get('name')),None)
                if chosen:
                    st.markdown('**'+Path(chosen['path']).name+'**')
                    st.caption(chosen['path'])
                    st.write(chosen.get('description') or '아직 저장된 분석 설명이 없습니다.')
                    st.caption('파일과 키워드 연결은 그래프 화면의 프로젝트 · 파일 · 키워드에서 확인하세요.')
    except (OSError,ValueError):
        st.caption('저장된 폴더 목록을 불러오지 못했습니다.')
    st.caption("● API 연결됨" if st.session_state.api_connected else "○ API 연결 안됨")
    with st.expander('GitHub · 버전 관리'):
        try:
            auth = project_api('/github/auth', timeout=10)
            if auth.get('authenticated'):
                st.caption('연결된 계정: ' + auth['user'])
            else:
                st.caption('GitHub CLI(gh) 인증을 사용합니다.')
                if st.button('GitHub 연결', disabled=busy):
                    project_api('/github/login', {})
                    st.rerun()
                if auth.get('instructions'):
                    st.code(auth['instructions'], language=None)
                st.link_button('브라우저에서 로그인 승인', 'https://github.com/login/device')
                if st.button('로그인 상태 새로고침'):
                    st.rerun()
            github_projects = project_api('/projects')
            if github_projects:
                selected = st.selectbox('GitHub 관리 프로젝트', [p['name'] for p in github_projects])
                repo = st.text_input('GitHub 저장소', placeholder='owner/repository')
                st.caption('GitHub에서 만든 저장소를 입력하세요. 새 프로젝트는 빈 저장소를 사용하세요.')
                action = st.selectbox('버전 작업', ['status', 'connect', 'versions', 'diff', 'restore', 'publish'],
                    format_func=lambda x: {'status':'연결·변경 상태', 'connect':'저장소 연결',
                        'versions':'버전 목록', 'diff':'현재와 버전 비교', 'restore':'버전 복원', 'publish':'새 버전 업로드'}[x])
                version = st.text_input('버전', placeholder='v9.0.0')
                st.caption('업로드는 .gitignore를 제외한 현재 변경을 커밋합니다. 복원 전에는 자동 백업합니다.')
                if st.button('GitHub 작업 실행', disabled=busy):
                    with st.spinner('GitHub 작업 중…'):
                        result = project_api('/projects/' + selected + '/github',
                            {'action': action, 'repository': repo, 'version': version}, timeout=3600)
                    st.json(result)
                st.caption('대화에 프로젝트 하나를 연결하면 “버전 목록 보여줘”, “v7으로 돌려줘”, “v9으로 올려줘”도 가능합니다.')
        except (OSError, ValueError) as exc:
            st.error('GitHub 연결 또는 작업 실패: ' + str(exc))
    live_clock()

if current_id is None:
    st.info('대화가 없습니다. 새 대화를 눌러 시작하세요.')
    st.stop()


def render_request_settings(conversation_id):
    """Show the per-request project, model, and execution controls."""
    global selected_model, valid_model
    work_mode = st.session_state.get('prompt_mode_'+conversation_id, 'plan')
    project_control, model_control, mode_control, refresh_control = st.columns(
        [1.45, 1.35, .9, .18], gap='small', vertical_alignment='center')
    try:
        projects = project_api('/projects', timeout=3)
        binding = project_api('/conversation-project/'+conversation_id, timeout=3)
        active_projects = binding.get('projects', [binding['project']] if binding.get('project') else [])
        project_lookup = {project['name']: project for project in projects}
        refresh_error = st.session_state.get('project_refresh_error_'+conversation_id)
        if refresh_error:
            st.warning(refresh_error)
        if active_projects:
            first = active_projects[0]
            project_label = Path(project_lookup.get(first, {}).get('path', first)).name
            if len(active_projects) > 1:
                project_label += f' 외 {len(active_projects)-1}개'
            project_label += ' · 연결됨'
        else:
            project_label = '프로젝트 설정'

        with project_control:
            with st.popover(project_label, icon=':material/folder:', use_container_width=True):
                notice = st.session_state.pop('project_notice_'+conversation_id, None)
                if notice:
                    st.success(notice)
                st.markdown('**이번 요청에서 참고할 프로젝트**')
                for name in active_projects:
                    project = project_lookup.get(name, {'name': name, 'path': name})
                    info, remove = st.columns([8, 1], vertical_alignment='center')
                    info.write(Path(project['path']).name)
                    info.caption(project['path'])
                    if remove.button('', icon=':material/close:', help='이 대화에서 연결 해제',
                                     key='detach_'+conversation_id+'_'+name, disabled=busy):
                        save_projects(conversation_id, [item for item in active_projects if item != name])
                        st.rerun()
                if not active_projects:
                    st.caption('연결된 프로젝트가 없습니다. 아래에서 폴더를 선택해주세요.')
                available = [project['name'] for project in projects if project['name'] not in active_projects]
                with st.form('add_saved_projects_'+conversation_id):
                    selected = st.multiselect('저장된 프로젝트', available,
                        format_func=lambda name: Path(project_lookup[name]['path']).name+' · '+project_lookup[name]['path'],
                        disabled=busy)
                    attach = st.form_submit_button('대화에 추가', disabled=busy or not available)
                if attach and selected:
                    save_projects(conversation_id, [*active_projects, *selected])
                    st.rerun()
                elif attach:
                    st.info('추가할 프로젝트를 먼저 선택해주세요.')
                st.divider()
                st.caption('새 폴더는 Finder에서 선택한 뒤 분석하여 추가합니다.')
                if st.button('Finder에서 폴더 추가', key='attach_folder_'+conversation_id,
                             icon=':material/folder_open:', disabled=busy):
                    with st.spinner('Finder에서 폴더를 선택한 뒤 파일을 분석하고 있습니다.'):
                        result = project_api('/projects/select-folder', {}, timeout=3600)
                        save_projects(conversation_id, [*active_projects, result['project_name']])
                    load_graph.clear()
                    st.rerun()
    except HTTPError as error:
        try:
            detail = json.load(error).get('detail')
            st.error(detail if isinstance(detail, str) else '프로젝트 연결 요청에 실패했습니다.')
        except (OSError, ValueError):
            st.error(f'프로젝트 연결 서버 오류 (HTTP {error.code})')
        finally:
            error.close()
    except ValueError as error:
        st.error(str(error))
    except OSError:
        st.warning('프로젝트 연결 상태를 불러오지 못했습니다. 개발 백엔드 상태를 확인해주세요.')
    with model_control:
        selected_model = st.selectbox('이번 요청의 답변 모델', model_ids, key='selected_model',
                                      disabled=not model_ids, placeholder='사용 가능한 모델 없음',
                                      label_visibility='collapsed')
        valid_model = selected_model in model_ids
    with mode_control:
        work_mode = st.radio('작업 모드', ['plan', 'build'], horizontal=True,
                             format_func=lambda value: 'Plan' if value == 'plan' else 'Build',
                             key='prompt_mode_'+conversation_id, disabled=busy,
                             label_visibility='collapsed',
                             help='Plan: 설명과 계획만 · Build: 즉시 실행')
    with refresh_control:
        if st.button('', icon=':material/refresh:', help='모델 목록 새로고침',
                     key='refresh_model_list', use_container_width=True):
            st.session_state.refresh_models = True
            st.rerun()
    if catalog.get('warning'):
        st.caption(catalog['warning'])
    return work_mode

chat_column = st.container(key='conversation_panel')

suggestion = None
if not st.session_state.messages:
    label = "학습 자료"
    chat_column.markdown('<div class="welcome"><div class="welcome-symbol">✳</div>'
                '<div class="eyebrow">A LITTLE CLARITY, EVERY DAY</div>'
                '<h1>생각을 꺼내는 공간.</h1>'
                f'<p>나의 {label}를 바탕으로, 흩어진 생각을 함께 정리해 보세요.</p></div>',
                unsafe_allow_html=True)
    prompts = [('핵심 정리', '학습 자료의 핵심 내용을 요약해줘.'),
               ('쉽게 이해하기', '학습 자료의 주요 개념을 예시와 함께 설명해줘.'),
               ('스스로 점검', '학습 자료를 바탕으로 복습 질문 5개를 만들어줘.')]
    with chat_column.container(key="suggestions"):
        for column, (title, prompt) in zip(st.columns(3), prompts):
            with column:
                if st.button(f"{title} ↗", help=prompt, use_container_width=True, disabled=busy or not valid_model):
                    suggestion = prompt
                st.caption(prompt)
else:
    title = conversations.load(current_id)["title"]
    chat_column.markdown(f'<div class="conversation-title">{escape(title)}</div>', unsafe_allow_html=True)

chat_scroll = chat_column.container(border=False, key="chat_scroll", height=520)
with chat_scroll:
    for message in st.session_state.messages:
        render_message(message, current_id)
    if busy:
        request_status(current_id)

approval_id = st.session_state.pop('pending_plan_approval', None)
with chat_column.container(key='prompt_composer'):
    work_mode = render_request_settings(current_id)
    prompt = st.chat_input("질문하거나, 대화 맥락을 반영한 그림을 요청하세요…",
                           accept_file='multiple',
                           file_type=['png', 'jpg', 'jpeg', 'gif', 'webp', 'txt', 'md', 'csv', 'json',
                                      'py', 'js', 'ts', 'html', 'css', 'pdf', 'docx'],
                           disabled=busy or not valid_model)
    if prompt:
        question = prompt.text.strip() or ('첨부한 자료를 분석하고 설명해주세요.' if prompt.files else '')
        uploaded_files = list(prompt.files)
    else:
        question = suggestion
        uploaded_files = []
is_plan_approval = approval_id is not None
if is_plan_approval:
    question = '계획 실행을 허용합니다.'
    work_mode = 'build'
if question:
    if not is_plan_approval:
        previous_approvals = [message['approval']['id'] for message in st.session_state.messages
                              if isinstance(message.get('approval'), dict)
                              and isinstance(message['approval'].get('id'), str)]
        st.session_state.invalidated_plan_approvals = list(dict.fromkeys([
            *st.session_state.invalidated_plan_approvals, *previous_approvals]))
        try:
            project_api('/conversation-approvals/'+current_id+'/invalidate', {}, timeout=3)
        except (OSError, ValueError, HTTPError):
            # The dispatch endpoint also invalidates approvals before handling this turn.
            pass
    try:
        images, attachments, attachment_names = prepare_uploads(uploaded_files)
    except ValueError as error:
        st.error(str(error))
        st.stop()
    history = list(st.session_state.messages)
    attachment_payload = {'images': images, 'documents': attachments}
    if not images and not attachments:
        previous = next((m['attachment_payload'] for m in reversed(history)
                         if m.get('attachment_payload')), {})
        images = previous.get('images', [])
        attachments = previous.get('documents', [])
    if not is_plan_approval:
        user_message = {"role": "user", "content": question, "attachments": attachment_names}
        if attachment_names:
            user_message['attachment_payload'] = attachment_payload
        st.session_state.messages.append(user_message)
        conversations.save(current_id, st.session_state.messages)
    from functools import partial
    from uuid import uuid4
    progress = Progress()
    st.session_state.request_progress = progress
    graph_request_id = uuid4().hex
    conversations.graph_update(current_id, graph_request_id, 'searching')
    def synchronized_request(question, mode, *, conversation_id, request_id, **kwargs):
        def retrieved(sources):
            conversations.graph_update(conversation_id, request_id, 'retrieved', sources)
        try:
            result = ask_api(question, mode, conversation_id=conversation_id, on_retrieved=retrieved, **kwargs)
            conversations.graph_update(conversation_id, request_id,
                                       'error' if result.get('error') else 'done', result.get('sources', []))
            return result
        except Exception:
            conversations.graph_update(conversation_id, request_id, 'error')
            raise
    request = partial(synchronized_request, question.strip(), mode, history=history, request_id=graph_request_id,
                       conversation_id=current_id, model=selected_model,work_mode=work_mode,
                       approval_id=approval_id,progress=progress, images=images, attachments=attachments)
    st.session_state.pending_request = st.session_state.request_queue.submit(
        conversations, current_id, list(st.session_state.messages), request)
    st.session_state.pending_conversation = current_id
    st.rerun()
