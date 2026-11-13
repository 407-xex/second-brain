"""GitHub account and registered-project version operations."""
import os
import re
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from .redaction import redact


class GitHub:
    def __init__(self, database):
        self.database = database
        self.lock = threading.RLock()
        self.login = None
        self.login_output = None

    def command(self, *args, cwd=None, timeout=120):
        try:
            result = subprocess.run(args, cwd=cwd, text=True, capture_output=True,
                                    timeout=timeout, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0',
                                                        'GH_PROMPT_DISABLED': '1'})
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError('Git/GitHub CLI 실행 실패: ' + type(exc).__name__) from None
        if result.returncode:
            raise ValueError(redact((result.stderr or result.stdout)[-4000:]))
        return result.stdout.strip()

    def auth(self):
        try:
            self.command('gh', 'auth', 'status', '--hostname', 'github.com')
            user = self.command('gh', 'api', 'user', '--jq', '.login')
            return {'authenticated': True, 'user': user}
        except ValueError as exc:
            output = ''
            if self.login_output:
                self.login_output.seek(0)
                output = self.login_output.read().decode(errors='replace')[-4000:]
            return {'authenticated': False, 'message': str(exc), 'instructions': redact(output),
                    'pending': self.login is not None and self.login.poll() is None,
                    'url': 'https://github.com/login/device'}

    def start_login(self):
        with self.lock:
            if self.auth()['authenticated']:
                return self.auth()
            if self.login is None or self.login.poll() is not None:
                if self.login_output:
                    self.login_output.close()
                self.login_output = tempfile.TemporaryFile()
                try:
                    self.login = subprocess.Popen(
                        ['gh', 'auth', 'login', '--hostname', 'github.com', '--git-protocol', 'https', '--web'],
                        stdin=subprocess.DEVNULL, stdout=self.login_output, stderr=subprocess.STDOUT,
                        env={**os.environ, 'BROWSER': 'true'})
                except OSError:
                    raise ValueError('GitHub CLI(gh)를 먼저 설치해주세요.') from None
            return self.auth()

    def close(self):
        if self.login and self.login.poll() is None:
            self.login.terminate()
            self.login.wait(timeout=10)
        if self.login_output:
            self.login_output.close()

    def path(self, name):
        project = next((p for p in self.database.projects() if p['name'] == name), None)
        if not project:
            raise ValueError('등록된 프로젝트를 선택해주세요.')
        return Path(project['path']).resolve()

    def root(self, path):
        root = Path(self.command('git', 'rev-parse', '--show-toplevel', cwd=path)).resolve()
        if root != path:
            raise ValueError('프로젝트 폴더 자체가 Git 저장소 루트여야 합니다.')

    def repository(self, value):
        value = re.sub(r'^https://github\.com/|^git@github\.com:', '', value.strip()).removesuffix('.git')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', value) or any(x in ('.', '..') for x in value.split('/')):
            raise ValueError('GitHub 저장소는 owner/repository 형식으로 입력해주세요.')
        return value

    def remote(self, path):
        url = self.command('git', 'remote', 'get-url', 'origin', cwd=path)
        if not url.startswith(('https://github.com/', 'git@github.com:')):
            raise ValueError('origin을 GitHub 저장소에 먼저 연결해주세요.')
        return self.repository(url)

    def version(self, value):
        if not re.fullmatch(r'v?\d+(?:\.\d+){0,2}(?:-[A-Za-z0-9.-]+)?', value or ''):
            raise ValueError('버전은 v9 또는 v9.0.0 형식으로 입력해주세요.')
        return value if value.startswith('v') else 'v' + value

    def resolve_version(self, path, version):
        version = self.version(version)
        tags = self.command('git', 'tag', '--list', cwd=path).splitlines()
        if version not in tags and version + '.0.0' in tags:
            version += '.0.0'
        if version not in tags:
            raise ValueError('해당 버전 태그가 없습니다: ' + version)
        return version

    def run(self, name, action, repository='', version=''):
        with self.lock:
            path = self.path(name)
            git = lambda *args: self.command('git', *args, cwd=path)
            if action == 'connect':
                repo = self.repository(repository)
                self.command('gh', 'repo', 'view', repo, '--json', 'nameWithOwner')
                # Do not initialize inside a parent repository.
                try:
                    root = git('rev-parse', '--show-toplevel')
                except ValueError:
                    root = None
                if root and Path(root).resolve() != path:
                    raise ValueError('상위 Git 저장소 내부 폴더는 별도 프로젝트로 연결할 수 없습니다.')
                if not root:
                    git('init', '-b', 'main')
                remotes = git('remote').splitlines()
                url = 'https://github.com/' + repo + '.git'
                if 'origin' in remotes and self.remote(path) != repo:
                    raise ValueError('이미 다른 origin이 연결되어 있습니다. 기존 연결을 먼저 확인해주세요.')
                if 'origin' not in remotes:
                    git('remote', 'add', 'origin', url)
                self.command('gh', 'auth', 'setup-git', '--hostname', 'github.com')
                return {'message': 'GitHub 연결 완료: ' + repo}
            self.root(path)
            repo = self.remote(path)
            if action == 'status':
                return {'repository': repo, 'branch': git('branch', '--show-current'),
                        'changes': git('status', '--short')}
            if action in ('versions', 'diff', 'restore', 'publish'):
                git('fetch', 'origin', '--tags')
            if action == 'versions':
                tags = git('tag', '--sort=-version:refname').splitlines()
                return {'repository': repo, 'versions': tags, 'message': '\n'.join(tags) or '저장된 버전이 없습니다.'}
            if action in ('restore', 'diff'):
                tag = self.resolve_version(path, version)
                if action == 'diff':
                    return {'message': git('diff', '--stat', 'refs/tags/' + tag, '--'), 'version': tag}
                git('rev-parse', '--verify', 'HEAD')
                backup = 'second-brain-backup/' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
                git('branch', backup)
                stash = None
                if git('status', '--porcelain'):
                    git('stash', 'push', '--include-untracked', '-m', backup)
                    stash = git('rev-parse', 'refs/stash')
                git('restore', '--source=refs/tags/' + tag, '--staged', '--worktree', '--', '.')
                return {'message': tag + ' 소스 복원 완료. 실행 중인 서비스는 재시작해야 적용됩니다.',
                        'backup_branch': backup, 'backup_stash': stash, 'version': tag}
            if action == 'publish':
                tag = self.version(version)
                if tag.count('.') == 0:
                    tag += '.0.0'
                branch = git('branch', '--show-current')
                if not branch:
                    raise ValueError('브랜치를 선택한 뒤 업로드해주세요.')
                if git('tag', '--list', tag):
                    raise ValueError('이미 존재하는 버전입니다. 새로운 버전을 지정해주세요.')
                self.command('gh', 'auth', 'setup-git', '--hostname', 'github.com')
                git('add', '-A')
                if git('diff', '--cached', '--name-only'):
                    git('commit', '-m', 'Release ' + tag)
                git('tag', '-a', tag, '-m', 'Release ' + tag)
                try:
                    git('push', '--atomic', 'origin', 'HEAD:refs/heads/' + branch, 'refs/tags/' + tag)
                except ValueError as exc:
                    git('tag', '-d', tag)
                    raise ValueError('업로드 실패. 로컬 커밋은 보존했습니다. ' + str(exc)) from None
                return {'message': tag + ' GitHub 업로드 완료', 'version': tag,
                        'url': 'https://github.com/' + repo + '/releases/tag/' + tag}
            raise ValueError('지원하지 않는 GitHub 작업입니다.')

    def chat(self, message, projects):
        """Recognize explicit version commands without sending shell text to an agent."""
        text = message.strip()
        # Only explicit standalone commands may mutate a repository.
        mutation = re.fullmatch(
            r'(?:지금\s*(?:상태|프로젝트)(?:를|을)?\s*)?(v\d+(?:\.\d+){0,2})(?:으로|로)?\s*'
            r'(?:(?:github|깃허브)에?\s*)?(돌려줘|돌려주세요|복원해줘|복원해주세요|올려줘|올려주세요|업로드해줘|업로드해주세요)[.!?\s]*',
            text, re.I)
        version = re.search(r'(?<![A-Za-z0-9])v\d+(?:\.\d+){0,2}(?![\d.])', text, re.I)
        action = None
        if re.search(r'버전\s*(목록|리스트)|(?:github|깃허브).*버전.*보여', text, re.I):
            action = 'versions'
        elif mutation and re.search(r'돌려|복원', mutation.group(2)):
            action = 'restore'
        elif mutation and re.search(r'올려|업로드', mutation.group(2)):
            action = 'publish'
        elif version and re.search(r'차이|비교|달라', text):
            action = 'diff'
        if not action:
            return None
        if not re.search(r'보여|알려|해줘|해주세요|돌려|올려|복원해|비교해', text):
            return None
        if len(projects) != 1:
            return {'handled': True, 'reply': '버전 작업을 할 프로젝트 하나를 대화에 연결해주세요.'}
        try:
            result = self.run(projects[0], action, version=version.group().lower() if version else '')
            reply = result['message']
            if result.get('backup_branch'):
                reply += '\n백업 브랜치: ' + result['backup_branch']
            if result.get('backup_stash'):
                reply += '\n변경 백업: ' + result['backup_stash']
            return {'handled': True, 'reply': reply, 'github': result}
        except ValueError as exc:
            return {'handled': True, 'reply': 'GitHub 작업 실패: ' + str(exc)}
