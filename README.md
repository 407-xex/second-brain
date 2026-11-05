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
