# Second Brain Orchestrator

Second Brain의 내부 개발 작업 백엔드입니다. 별도 사용자 UI는 제공하지 않습니다.
대화, Finder 폴더 선택과 파일 분석은 기존 Second Brain 대시보드
`http://127.0.0.1:8501`에서 사용합니다. 8001번 포트는 내부 API용입니다.

자연어 요청을 받아 OpenAI function calling으로 개발 작업 여부를 판단하고,
필요하면 실제 OpenCode CLI를 실행하는 FastAPI 백엔드입니다.

## 설치

Python 3.11 이상과 OpenCode CLI가 필요합니다. 아래 명령은 이 디렉터리에서 실행합니다.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

`.env`의 `OPENAI_API_KEY`를 입력하세요. `OPENAI_MODEL`은 function calling을 지원해야 합니다.
MathBong 키는 `OPENAI_BASE_URL=https://llm.mathbong.com/v1`,
`OPENAI_MODEL=bssm-codex-gpt-5.5`와 함께 사용합니다.
`OPENCODE_MODEL=mathbong/bssm-codex-gpt-5.5`는 모델 이름이며 API 키를 넣는 항목이 아닙니다.
OpenCode는 공식 설치 안내 https://opencode.ai/docs/ 에 따라 설치하고 제공자 인증을 설정하세요.
OpenAI 라우팅 API와 OpenCode 내부 모델의 인증은 별도입니다.

```bash
opencode --version
opencode auth login
opencode run --help
```

`OPENCODE_BIN`은 CLI 이름 또는 실행 파일 절대 경로입니다. 선택 사항인
`OPENCODE_MODEL`은 OpenCode의 `provider/model` 형식입니다.
파일 작성과 명령 실행 권한은 설치된 OpenCode 설정을 따릅니다.
비대화형으로 실행되므로 권한 때문에 작업이 거부되면 실행 로그에서 확인하세요.

## 실행

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 1
```

앱의 업무 엔드포인트는 `POST /chat` 하나이며, API 문서는 `/docs`입니다.
이 서버는 로컬/신뢰 환경용입니다. 프로젝트 목록과 작업 공간을 공유하므로
외부 다중 사용자 서비스에 연결할 때는 사용자 인증과 사용자별 실행 환경을 별도로 구성해야 합니다.

## Finder에서 폴더 선택하기

기존 Second Brain 대시보드(8501)의 작업 설정에서 이름 입력 없이
`Finder에서 폴더 선택 · 파일 분석`을 누르면 macOS 기본 폴더 선택 창이 열립니다.
선택한 폴더가 프로젝트로 등록되고 파일 분석이 시작됩니다. 경로를 직접 입력할 필요가
없습니다. 폴더 선택 창은 서버를 실행한 Mac의 화면에서만 열리므로 서버는 `127.0.0.1`로
실행하세요.

## Version 4 대화 흐름

실제 대시보드는 `/dispatch/stream`으로 대화와 모드를 전달합니다.
대화별로 여러 프로젝트를 연결할 수 있습니다. Plan은 저장된 분석과 관련 파일로
답변합니다. Build는 파일 스캔 없이 대화에서 합의한 요구를 2~5문장으로 전달하고
추가 승인 없이 OpenCode를 실행합니다. 작업 대상이 모호하면 프로젝트를 질문합니다.
성공 보고 시 결과 요약으로 종료하며, 실패하면 원래 요구와 보고된 문제를 담아
한 번만 재시도합니다(총 2회). 성공 뒤 프로젝트 재분석을 기다리지 않습니다.
아래 `/chat` 예시는 기존 내부 개발 API 예시로, 대시보드 흐름과는 별도입니다.

## 요청 예시

일반 질문은 OpenCode를 실행하지 않고 답변합니다.

```bash
curl http://127.0.0.1:8001/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"파이썬 리스트가 뭔지 쉽게 설명해줘"}'
```

프로그램 제작 요청:

```bash
curl --max-time 1200 http://127.0.0.1:8001/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"프로젝트 이름은 todo-cli로 해줘. 할 일을 추가하고 목록을 보는 파이썬 CLI를 만들고 JSON 파일에 저장해줘. 테스트와 실행 방법도 포함해줘."}'
```

응답의 `conversation_id`를 후속 요청에 넣으면 같은 대화를 이어갑니다.

```bash
curl --max-time 1200 http://127.0.0.1:8001/chat \
  -H 'Content-Type: application/json' \
  -d '{"conversation_id":"응답에서_받은_32자리_ID","message":"todo-cli 프로젝트에 할 일 삭제 기능을 추가해줘"}'
```

응답 구조:

```json
{
  "conversation_id": "32자리 대화 ID",
  "reply": "완성된 내용과 실행 방법을 쉽게 설명한 답변",
  "runs": [],
  "projects": []
}
```

개발 작업의 `runs`에는 상태, 프로젝트 이름/경로, 지시서 경로, 종료 코드,
출력 로그 일부가 담깁니다. 상태는 `success`, `error`, `timeout`, `not_installed`,
`interrupted`입니다. 종료 코드 0이 모든 기능의 정확성을 보장하지는 않습니다.

## 처리 과정과 저장

### 자연어 프로젝트 선택

새 대화에서 제작/수정 도구 호출이 발생하면 전체 프로젝트의 이름·설명·경로를
LLM에 전달해 기존 프로젝트를 찾습니다. 확실한 일치는 즉시 사용하고, 후보가
여러 개면 선택 질문을, 일치가 없으면 새 프로젝트 시작 확인을 반환합니다.
같은 `conversation_id`로 답하면 원래 작업지시서를 유지한 채 폴더를 확정합니다.
확정된 폴더와 대기 중인 질문은 SQLite에 저장되어 재시작 후에도 이어집니다.
기존 대화의 성공한 실행 기록이 있으면 해당 폴더를 우선 재사용합니다.

시작 시 `projects.description` 컬럼과 `project_selection` 테이블을 자동 추가합니다.
신규 프로젝트는 최초 요청을 LLM 호출 1회로 요약해 설명에 저장합니다.
기존 프로젝트의 설명은 빈 문자열로 유지되며 이름과 경로로도 검색 가능합니다.

1. SQLite에 사용자 메시지를 저장하고 최근 10개 대화 턴과 프로젝트 목록을 OpenAI에 전달합니다.
2. 모델이 `run_opencode(project_name, spec)` 호출 여부를 판단합니다.
3. `data/runs/<run_id>/spec.md`에 상세 작업지시서를 저장합니다.
4. `projects/<project_name>`에서 `opencode run <지시> --file <spec 경로>`를 실행합니다.
   등록된 외부 프로젝트는 해당 폴더에서 실행합니다. 작업 폴더는 subprocess의 `cwd`로 지정하며, `run`에서 지원하지 않는 `--dir` 옵션은 전달하지 않습니다.
5. 실행 결과를 도구 응답으로 OpenAI에 전달해 쉬운 말로 결과를 설명합니다.

같은 프로젝트 이름은 동일 폴더를 재사용합니다. 대화별·프로젝트별 잠금으로
동시 수정 충돌을 방지하므로 반드시 단일 worker로 실행하세요.
요청 연결이 끊겨도 서버가 살아 있으면 백그라운드 작업과 저장은 계속됩니다.
서버 재시작 시 미완료 실행은 `interrupted`로 표시되며 자동 재실행하지 않습니다.

`OPENCODE_TIMEOUT` 기본값은 900초, `OPENAI_TIMEOUT`은 120초입니다.
시간 초과 시 POSIX 환경에서는 자식 프로세스 그룹까지 종료합니다.
표준 출력/오류는 파일로 저장하고 마지막 16KB만 API와 LLM에 전달합니다.
전체 기록은 `data/orchestrator.sqlite3`, 실행 로그는 `data/runs/`에 있습니다.
환경변수의 상대 경로는 이 프로젝트 디렉터리를 기준으로 해석합니다.

`.env`, 생성 프로젝트, 실행 지시서/로그와 대화 DB는 Git에서 제외됩니다.

## 테스트

```bash
python -m unittest discover -s tests -v
```

테스트는 OpenAI 응답을 모의 처리하며, subprocess는 임시 Python 실행 파일을 사용해
생성/수정, 종료 오류, 미설치, 시간 초과를 검증합니다. 실제 API 과금은 발생하지 않습니다.
# Execution verification

Every Build runs in an isolated Git worktree; OpenCode never runs in the registered
project folder. Projects with a QA policy also require `REVIEW_MODEL` and pass the
full verification gate. Changes remain in the isolated worktree for explicit
integration; they are not automatically applied to the project. A project that
cannot create an isolated Git worktree is blocked rather than run directly.
See [EXECUTION_GATES.md](EXECUTION_GATES.md) for setup and enforcement boundaries.
