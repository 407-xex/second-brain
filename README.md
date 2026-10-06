# Second Brain RAG

## Version 4

- 대화별로 여러 프로젝트를 연결하고 함께 검색합니다.
- 상단 프로젝트 메뉴에서 저장된 폴더 추가, Finder 폴더 등록, 연결 해제를 제공합니다.
- 그래프는 별도 탭에서 열며 프로젝트(RAG), 일기, 학습 자료, 현재 활성 노드로 나눕니다.
- 그래프는 연결된 대화의 검색 상태를 2초마다 확인합니다.
- 진행 상태, 토큰 사용량, 실행 로그와 파일 변경 결과를 표시합니다.
- Build는 대화에서 결정한 요구를 짧게 전달하고 OpenCode를 즉시 실행합니다.
- 실행 전 파일 분석을 생략하며, 성공 보고 시 종료합니다. 실패 시 원래 요구와 오류 설명으로 한 번만 재시도합니다(총 2회).

기존 대시보드(`http://127.0.0.1:8501`)에서 개발 요청을 입력하면 내부
오케스트레이터가 프로젝트를 선택하고 OpenCode를 실행합니다. 폴더 등록과
파일 분석은 상단 프로젝트 메뉴에서 진행합니다. 이름 입력 없이
`Finder에서 폴더 선택 · 파일 분석`을 누르면 Finder에서 작업 폴더를 선택할 수 있습니다.
경로를 직접 입력할 필요가 없습니다.

대화별 다중 프로젝트 연결과 해제를 지원합니다. Plan 모드는 연결된 프로젝트의
저장된 분석 및 관련 파일을 근거로 설명합니다. Build 모드는 대화 기반의 짧은
작업 지시를 작성해 추가 승인 없이 OpenCode를 실행합니다.
실행 보고를 요약하며 실패한 경우 최대 1회 재시도합니다. 성공 후 자동 파일 재분석은 하지 않습니다.
파일 분석 및 프로젝트/파일/키워드 그래프 데이터는 SQLite에 저장됩니다.

기존 API와 대시보드 외에 내부 개발 백엔드를 함께 실행해야 합니다.
`second-brain-orchestrator/README.md`의 설치·환경 설정 후 해당 디렉터리에서:

```bash
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 1
```

기본 내부 주소는 `http://127.0.0.1:8001`이며 메인 서버 환경변수
`ORCHESTRATOR_URL`로 변경할 수 있습니다. 사용자 대화는 계속 8501에서 진행합니다.

Obsidian 일기와 학습 자료를 검색해 질문에 답하는 개인용 RAG(Retrieval-Augmented Generation) 서비스입니다. FastAPI가 검색과 답변 생성을 처리하고, Streamlit 대시보드에서 대화와 기억 그래프를 제공합니다.

## 주요 기능

- Obsidian Markdown 일기를 감시해 변경 내용을 검색 인덱스에 반영
- 날짜, 청크 의미 유사도, 파일 전체 키워드 유사도를 함께 활용한 일기 검색
- 일기 또는 학습 자료 기반의 한국어 질의응답과 출처 표시
- MathBong API의 사용 가능 모델 선택 및 대화 이력 저장
- 검색된 자료의 관계를 보여 주는 기억 그래프
- 대화별 작업 폴더에서 파일을 생성하거나 수정하는 도구 모드

## 구성

| 구성 요소 | 역할 |
| --- | --- |
| `api/server.py` | FastAPI API, 검색, 답변 생성, 일기 동기화 시작 |
| `dashboard/app.py` | Streamlit 대화 UI 및 기억 그래프 |
| `watcher/` | Obsidian 일기 변경 감지와 증분 동기화 |
| `storage/` | 임베딩 검색, 학습 자료 저장소, 그래프 |
| `llm/` | MathBong API 호출과 파일 도구 |

## 요구 사항

- Python 3.11 이상
- Obsidian 일기 Markdown 폴더
- MathBong API 키 및 인터넷 연결
- 최초 임베딩 생성 시 `sentence-transformers` 모델 캐시

답변 생성, 자연어 날짜·검색 의도 분석, 그래프 핵심어 추출은 MathBong API를 사용합니다. 검색용 SentenceTransformer 임베딩은 로컬에서 수행합니다.

## 설치 및 설정

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

`.env`에서 아래 값을 설정합니다. 경로는 절대 경로를 사용하고, API 키는 저장소에 커밋하지 마세요.

```dotenv
OBSIDIAN_VAULT_PATH="/absolute/path/to/your/diary"
MATHBONG_API_KEY="your-api-key"
MATHBONG_BASE_URL="https://llm.mathbong.com/v1"
MATHBONG_DEFAULT_MODEL="bssm-codex-gpt-5.5"

# 학습 자료 검색을 사용할 때만 설정합니다.
STUDY_PATH="/absolute/path/to/Study"

API_PORT=8000
DASHBOARD_PORT=8501
```

학습 자료 폴더는 `Study`라는 이름의 디렉터리여야 합니다. 일기와 학습 자료 모두 Markdown 파일을 사용합니다.

## 실행

API와 대시보드를 각각 별도 터미널에서 실행합니다.

```bash
# 터미널 1: API
.venv/bin/python api/server.py
```

```bash
# 터미널 2: dashboard
.venv/bin/streamlit run dashboard/app.py --server.port 8501 --browser.gatherUsageStats false
```

브라우저에서 `http://127.0.0.1:8501`을 열어 사용합니다. API 상태는 `http://127.0.0.1:8000/health`에서 확인할 수 있습니다. 포트를 변경했다면 `.env`의 `API_PORT`, `DASHBOARD_PORT`와 Streamlit 실행 옵션을 일치시키세요.

## 자료 준비

서버는 시작 시 저장된 임베딩 데이터(`data/embedded_chunks.json` 또는 프로젝트 루트의 `embedded_chunks.json`)를 로드합니다. 새 일기 전체를 초기화하거나 기존 임베딩을 다시 만들 때는 다음 순서로 실행합니다.

```bash
.venv/bin/python load_diary.py
.venv/bin/python chunk_diary.py
.venv/bin/python embed_chunks.py
```

`embed_chunks.py`는 로컬에 캐시된 `paraphrase-multilingual-MiniLM-L12-v2` 모델만 사용합니다. 캐시가 없으면 먼저 인터넷이 연결된 환경에서 해당 모델을 내려받아 캐시를 준비해야 합니다. API가 실행된 뒤의 일기 변경은 파일 감시기가 증분 반영합니다.

임베딩을 만들거나 일기 파일을 동기화할 때, 각 파일의 경로·파일명과 모든 청크 본문에서 인물, 주제, 장소 등의 키워드를 미리 추출해 `file_keywords` 메타데이터로 저장합니다. 검색 시에는 질문을 이 저장된 파일 키워드 벡터 및 정확한 키워드 일치와 먼저 비교해 파일 후보를 고릅니다. 따라서 파일명에 인물 이름이 없어도 해당 인물이 본문에 기록된 파일을 선택합니다. 선택된 파일 안에서만 다시 청크 유사도를 계산하고 필요한 본문만 API에 전송합니다.

명확한 날짜는 코드로 계산하며, 나머지 질문은 MathBong API가 날짜와 검색 의도를 분석합니다. 날짜 분석은 대시보드에서 선택한 모델을 사용하고, 그래프 핵심어 추출은 `MATHBONG_DEFAULT_MODEL`을 사용해 결과를 캐시합니다.

## 테스트

```bash
.venv/bin/python -m unittest discover -p 'test_*.py'
```

특정 기능은 개별 테스트로 확인할 수 있습니다.

```bash
.venv/bin/python test_retrieval.py
.venv/bin/python test_memory_graph.py
```

## 보안 및 데이터

- `.env`에는 API 키와 개인 자료 경로가 포함될 수 있으므로 공유하거나 커밋하지 마세요.
- 원본 Markdown과 검색 데이터는 로컬에 보관됩니다.
- 답변에 필요한 검색 청크와 질문은 MathBong API로 원문 그대로 전송됩니다.
- 작업 도구 모드가 만든 파일은 `~/Desktop/SecondBrain/<대화 ID>`에 저장됩니다.
