"""Resolve project identity before invoking the unchanged code runner."""
import json
from pathlib import Path

from .redaction import redact
from .usage import record


class ProjectSelection:
    def __init__(self, settings, database, client):
        self.settings, self.database, self.client = settings, database, client

    async def json(self, system, payload):
        response = await self.client.chat.completions.create(
            model=self.settings.model, messages=[
                {'role': 'system', 'content': system + ' JSON 객체만 반환하세요.'},
                {'role': 'user', 'content': json.dumps(redact(payload), ensure_ascii=False)}])
        record(response)
        text = response.choices[0].message.content or '{}'
        if text.strip().startswith('```'):
            text = text.strip().split('\n', 1)[1].rsplit('```', 1)[0]
        value = json.loads(text)
        if not isinstance(value, dict):
            raise ValueError('Invalid project selection')
        return value

    async def choose(self, identifier, utterance, arguments):
        state = self.database.selection(identifier)
        projects = self.database.projects()
        by_name = {p['name']: p for p in projects}
        if state.get('selected'):
            name = state['selected']
        elif state.get('pending'):
            pending = state['pending']
            decision = await self.json(
                '이전 프로젝트 확인 질문에 대한 답을 해석하세요. 명확한 선택만 selected에 이름으로 반환하세요. '
                '새 프로젝트 시작에 명시적으로 동의하면 create:true, 취소하면 cancel:true. '
                '모호하면 {}. 후보 외 프로젝트를 고르지 마세요.',
                {'pending': pending, 'answer': utterance})
            if decision.get('cancel') is True:
                self.database.save_selection(identifier, {})
                return None, '프로젝트 작업을 취소했습니다.'
            name = decision.get('selected')
            if name not in pending['candidates']:
                name = pending['arguments']['project_name'] if not pending['candidates'] and decision.get('create') is True else None
            if not name:
                return None, pending['question']
            arguments = pending['arguments']
            utterance = pending['request']
        else:
            decision = await self.json(
                '유저 발화와 가장 일치하는 기존 프로젝트를 골라주세요. '
                '확신이 높으면 {"match":"이름","confidence":"high"}, '
                '애매하면 {"candidates":["이름1","이름2"],"confidence":"low"}, '
                '없거나 새 프로젝트 요청이면 {"match":null}. 목록의 이름만 사용하세요.',
                {'request': utterance, 'projects': [{'name': p['name'], 'description': p['description'], 'path': p['path']} for p in projects]})
            name = decision.get('match') if decision.get('confidence') == 'high' else None
            if name not in by_name:
                candidates = decision.get('candidates', [])
                if not isinstance(candidates, list):
                    raise ValueError('Invalid candidates')
                candidates = list(dict.fromkeys(c for c in candidates if isinstance(c, str) and c in by_name))
                question = (' / '.join(candidates) + ' 중 어떤 프로젝트를 말씀하시나요?') if candidates else '일치하는 기존 프로젝트가 없습니다. 새 프로젝트로 시작할까요?'
                self.database.save_selection(identifier, {'pending': {'arguments': arguments,
                    'request': utterance, 'candidates': candidates, 'question': question}})
                return None, question
        if name in by_name:
            expected = (self.settings.projects / name).resolve()
            actual = Path(by_name[name]['path']).resolve()
            if not actual.is_dir():
                return None, '저장된 프로젝트 경로를 확인해주세요. 폴더를 찾지 못했거나 실행 경로와 다릅니다.'
        description = None
        if name not in by_name:
            value = await self.json('최초 사용자 요청을 짧은 한 문장으로 요약해 {"description":"설명"}으로 반환하세요.', {'request': utterance})
            description = value.get('description')
            if not isinstance(description, str) or not description.strip():
                raise ValueError('Invalid description')
        self.database.save_selection(identifier, {'selected': name})
        return {**arguments, 'project_name': name, '_description': description}, None
