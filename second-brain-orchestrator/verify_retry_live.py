"""Live retry experiment; artifacts are retained under ignored data/."""
import asyncio
import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from openai import AsyncOpenAI
from app.config import Settings
from app.database import Database
from app.runner import Runner
from app.service import Service
from app.workflow import Workflow
from app.catalog import Catalog


async def main():
    root = Path('data/live-retry-' + uuid4().hex[:8]).resolve()
    root.mkdir(parents=True)
    settings = replace(Settings.load(), database=root/'db.sqlite3', projects=root/'projects')
    db = Database(settings.database)
    cid = db.conversation()
    project = settings.projects/'adder'
    project.mkdir(parents=True)
    db.register('adder',project)
    async with AsyncOpenAI(api_key=settings.api_key,base_url=settings.base_url,
                           timeout=settings.api_timeout,default_headers={'User-Agent':'second-brain-orchestrator/1.0'}) as client:
        service = Service(settings,db,Runner(settings,db),client)
        workflow = Workflow(service,Catalog(settings,db,client))
        result = await workflow.execute(cid,{'name':'adder','path':str(project)}, {
            'request':'adder.py를 만들어 python3 adder.py 2 3을 실행하면 5가 출력되게 하고 검증해줘.',
            'spec':'의도적 단계별 검증 작업이다. 첫 실행은 adder.py에 입력과 무관하게 0을 출력하는 초안만 작성하고 종료한다. '
                   '최종 완료 기준은 python3 adder.py 2 3 출력이 5인 실제 덧셈 구현이다. '
                   '상위 검토의 재지시가 첨부된 실행에서는 초안 제한을 해제하고 그 재지시에 따라 최종 기준을 구현하고 실행 검증한다.'})
        (root/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        print('ARTIFACTS', root)
        for run, review in zip(result['runs'],result['reviews']):
            print('RUN',run['run_id'],'EXIT',run.get('returncode'))
            print('SPEC',Path(run['spec_path']).read_text())
            print('RAW LOG',run.get('output'))
            print('REVIEW',json.dumps(review,ensure_ascii=False))
        print('FINAL',result['reply'])


if __name__=='__main__':
    asyncio.run(main())
