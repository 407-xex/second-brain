"""Internal HTTP bridge; Second Brain remains the only user-facing chat."""
import json
import os
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def dispatch(payload, on_status):
    base = os.getenv('ORCHESTRATOR_URL','http://127.0.0.1:8001').rstrip('/')
    request = Request(base+'/dispatch/stream',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    result = None
    try:
        with urlopen(request,timeout=3600) as response:
            for line in response:
                event = json.loads(line)
                if event.get('type')=='status':
                    on_status(event['message'])
                elif event.get('type')=='result':
                    result = event['result']
                    from llm.usage import record
                    for usage in event.get('usage',[]):
                        record(usage)
                elif event.get('type')=='error':
                    from llm.usage import record
                    for usage in event.get('usage',[]):
                        record(usage)
                    raise RuntimeError(event['detail'])
    except (OSError,ValueError) as exc:
        raise RuntimeError('개발 작업 서비스 연결이 끊겼습니다.') from exc
    if result is None:
        raise RuntimeError('개발 작업 결과를 받지 못했습니다.')
    return result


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
