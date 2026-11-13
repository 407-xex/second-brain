# Second Brain

학습 자료 검색과 프로젝트 개발 작업을 위한 로컬 AI 도구입니다.
Streamlit 대시보드에서 대화를 관리하고, FastAPI와 내부 오케스트레이터가
자료 검색 및 OpenCode 실행을 처리합니다.

## 주요 기능

- Markdown 학습 자료의 키워드·의미 검색과 출처 기반 한국어 답변
- 대화별 다중 프로젝트 연결, Finder 폴더 등록 및 파일 분석
- Plan, Build
- 프로젝트와 학습 자료의 기억 그래프 및 현재 검색 노드 표시
- 모델 선택, 대화 저장, 진행 상태와 토큰 사용량 표시
- 채팅 문맥을 반영한 이미지 생성, 로컬 파일 저장 및 대화 내 표시
- 실행 로그 및 생성·수정·삭제 파일 표시

## 설치

Python 3.11 이상과 MathBong API 키가 필요합니다.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

`.env`에 `MATHBONG_API_KEY`, `MATHBONG_BASE_URL`,
`MATHBONG_DEFAULT_MODEL`을 설정합니다.
이미지 생성을 사용하려면 제공자가 지원하는 이미지 모델을 `MATHBONG_IMAGE_MODEL`에 설정하세요
(기본값: `gpt-image-1`). 채팅에서 그림을 요청하면 직전 대화와 현재 요청을 바탕으로
이미지 프롬프트를 만들며, 생성 파일은 `data/generated-images/`에 저장됩니다.
학습 자료 검색을 사용하려면 `STUDY_PATH`를 Markdown 파일이 있는
`Study` 폴더의 절대 경로로 지정하세요.

학습 검색 모델은 `paraphrase-multilingual-MiniLM-L12-v2`입니다.
검색 전 해당 SentenceTransformer 모델의 로컬 캐시를 준비해야 합니다.
모델은 학습 자료를 처음 검색하거나 그래프로 열 때 로드되며,
API 시작과 프로젝트 작업에는 학습 모델이나 사전 생성 인덱스가 필요하지 않습니다.

## 실행

설치와 `.env` 설정을 마쳤다면 터미널 3개에서 각각 실행하세요.

```bash
# 터미널 1: 메인 API
cd /Users/kimgarden/second-brain-rag
.venv/bin/python api/server.py
```

```bash
# 터미널 2: 개발 백엔드
cd /Users/kimgarden/second-brain-rag/second-brain-orchestrator
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 1
```

```bash
# 터미널 3: 대시보드
cd /Users/kimgarden/second-brain-rag
.venv/bin/streamlit run dashboard/app.py --server.port 8501 --browser.gatherUsageStats false
```

브라우저에서 **http://127.0.0.1:8501**을 여세요. 종료는 각 터미널에서 `Ctrl+C`입니다.
설치 위치가 다르면 위 `cd` 경로를 바꾸세요.

- 메인 API 포트는 `.env`의 `API_PORT`를 사용합니다(현재 환경: `8010`, 기본값: `8000`).
- 개발 백엔드 최초 설치: `second-brain-orchestrator/README.md` 참고.
- Build는 QA 정책과 `REVIEW_MODEL` 설정이 필요합니다. 검증된 변경은 별도 작업 폴더에서 병합 대기합니다. 설정 방법은 `second-brain-orchestrator/EXECUTION_GATES.md`를 참고하세요.

## 구성

| 경로 | 역할 |
| --- | --- |
| `api/server.py` | 검색·답변 API와 프로젝트 요청 중계 |
| `dashboard/` | 대화 UI, SQLite 대화 저장, 그래프 |
| `storage/study_store.py` | 학습 자료 인덱스와 검색 |
| `storage/embeddings.py` | 로컬 임베딩 모델 |
| `storage/memory_graph.py` | 자료·키워드 그래프 |
| `llm/` | MathBong 호출, 파일 도구, 오케스트레이터 연결 |
| `second-brain-orchestrator/` | 프로젝트 분석 및 실행 백엔드 |

## 테스트

```bash
.venv/bin/python -m unittest discover -p 'test_*.py'
```

오케스트레이터 디렉터리에서도 별도로 실행합니다.

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```

## 데이터

- `.env`에는 API 키와 로컬 경로가 있으므로 공유하지 마세요.
- 대화와 그래프 상태는 `data/conversations.sqlite3`에 저장됩니다.
- 검색 청크와 질문은 답변 생성을 위해 MathBong API로 전송됩니다.
- 학습 자료 그래프의 핵심어 추출도 외부 API를 사용하고 결과를 로컬 캐시합니다.
- 파일 도구의 작업 폴더는 `~/Desktop/SecondBrain/<대화 ID>`입니다.
# v9: GitHub 프로젝트 버전 관리

사이드바의 **GitHub · 버전 관리**에서 계정을 인증하고 등록된 프로젝트마다 GitHub 저장소를 연결할 수 있습니다. 서버 컴퓨터에 Git과 GitHub CLI(`brew install gh`)가 필요합니다.

1. **GitHub 연결**을 누르고 **로그인 상태 새로고침**으로 표시된 일회용 코드를 확인합니다.
2. 브라우저의 GitHub 승인 페이지에서 코드를 입력한 뒤 로그인 상태를 새로고침합니다.
3. 관리할 프로젝트와 기존 GitHub 저장소(`owner/repository`)를 선택하고 **저장소 연결**을 실행합니다. Git 저장소가 아닌 폴더는 초기화합니다. 새 프로젝트용 원격 저장소는 GitHub에서 비어 있는 상태로 생성해주세요.
4. 버전 목록, 현재 변경 상태, 태그와의 차이, 복원, 새 버전 업로드를 실행합니다.

대화에 프로젝트 하나를 연결하면 `버전 목록 보여줘`, `v7으로 돌려줘`, `v7과 지금 차이를 알려줘`, `지금 상태를 v9으로 올려줘` 명령도 사용할 수 있습니다. 이 명령은 Plan/Build 설정과 별도로 직접 Git 기능을 호출하며 OpenCode를 실행하지 않습니다. 복잡한 문장 대신 위 명령 형식을 사용하세요.

- 복원은 현재 HEAD의 백업 브랜치와 변경 파일(미추적 파일 포함)의 stash를 만든 뒤 지정 태그의 추적 소스를 복원합니다. 브랜치 이력을 되감거나 원격을 변경하지 않습니다. 백업 식별자는 결과에 표시됩니다.
- `.gitignore` 대상 로컬 데이터는 복원/업로드 대상에서 제외됩니다. 이미 Git에 추적된 데이터는 버전 관리 대상입니다.
- 업로드는 현재 변경 전체를 커밋하고 새 태그와 현재 브랜치를 원격에 atomic push합니다. 기존 태그 덮어쓰기나 force push는 하지 않습니다. `v9`는 업로드 시 `v9.0.0`으로 정규화합니다.
- 태그를 업로드하며 별도의 GitHub Release 설명은 생성하지 않습니다. 업로드 실패 시 로컬 커밋은 보존하고 이번에 만든 태그만 제거하여 재시도할 수 있게 합니다.
- 실행 중인 프로그램 자체를 복원한 경우 필요한 의존성 설치와 서버 재시작은 별도로 수행해야 합니다. 저장된 프로젝트 분석도 필요하면 새로 분석해주세요.
- 인증은 서버 컴퓨터의 GitHub CLI 계정을 공유합니다. 개인용 로컬 실행을 전제로 하며 비밀번호나 토큰을 대화에 입력하지 않습니다.
