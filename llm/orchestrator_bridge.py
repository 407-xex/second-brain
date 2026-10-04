"""Internal HTTP bridge; Second Brain remains the only user-facing chat."""
import json
import os
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def call(path, payload=None):
    base = os.getenv('ORCHESTRATOR_URL','http://127.0.0.1:8001').rstrip('/')
    request = Request(base+path, data=json.dumps(payload).encode() if payload is not None else None,
                      headers={'Content-Type':'application/json'})
    try:
        with urlopen(request, timeout=3600) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            detail = json.load(exc).get('detail')
        except (OSError,ValueError):
            detail = None
        finally:
            exc.close()
        if isinstance(detail,list):
            detail = '입력 형식이 올바르지 않습니다. 프로젝트 이름은 영문 소문자·숫자·하이픈·밑줄로 1~64자 입력해주세요.'
        raise RuntimeError(detail if isinstance(detail,str) else f'개발 백엔드 오류 (HTTP {exc.code})') from exc
    except (OSError,ValueError) as exc:
        raise RuntimeError('개발 작업 서비스에 연결하지 못했습니다. 8001번 백엔드 실행 상태를 확인해주세요.') from exc
