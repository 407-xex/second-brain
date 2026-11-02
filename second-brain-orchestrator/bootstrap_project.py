"""Generate review-required QA policy and navigation drafts without running scripts."""
import argparse
import json
import os
import re
from pathlib import Path

from app.config import Settings


def bootstrap(root, name, policy_dir):
    root = root.expanduser().resolve()
    if not root.is_dir() or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', name):
        raise ValueError('Provide an existing repository and a valid registered project name.')
    targets = [root / 'FEATURE_MAP.json', policy_dir / (name + '.json')]
    if any(path.exists() for path in targets):
        raise ValueError('Draft target already exists; existing maps and policies are never overwritten.')
    package = root / 'package.json'
    scripts = json.loads(package.read_text()).get('scripts', {}) if package.is_file() else {}
    manager = ('pnpm' if (root/'pnpm-lock.yaml').exists() else
               'yarn' if (root/'yarn.lock').exists() else
               'bun' if (root/'bun.lock').exists() or (root/'bun.lockb').exists() else 'npm')
    commands = [[manager, 'run', key] for key in ('test', 'lint', 'build') if key in scripts]
    groups = {}
    excluded = {'.git', '.venv', 'node_modules', 'dist', 'build', '__pycache__', 'coverage'}
    for directory, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in excluded and not d.startswith('.')
                         and not (Path(directory)/d).is_symlink())
        for filename in sorted(names):
            path = Path(directory)/filename
            if path.is_symlink() or path.suffix not in {'.py', '.ts', '.tsx', '.js', '.jsx', '.go', '.rs', '.html'}:
                continue
            relative = path.relative_to(root).as_posix()
            parts = relative.split('/')
            group = '/'.join(parts[:2]) if len(parts) > 2 else parts[0] if len(parts) > 1 else 'root'
            entry = groups.setdefault(group, {'feature': group, 'files': [], 'tests': [],
                                              'url': None, 'selectors': [], 'rules': []})
            is_test = bool(re.search(r'(^|/)(?:tests?|__tests__)/|(^|/)test_|[._](test|spec)\.', relative))
            field = 'tests' if is_test else 'files'
            if len(entry[field]) < 20:
                entry[field].append(relative)
    policy = {'draft': True, 'allowNewTests': False,
              'reproduce': commands[0] if commands else ['python3', '-B', 'tests/reproduce_bug.py'],
              'expected_failure': 'TODO: replace with the specific failing assertion',
              'verify': commands or [['python3', '-B', '-m', 'unittest', 'discover']],
              'protected': [],
              'notes': 'Review commands (watch modes are unsuitable), install dependencies, supply a real '
                       'reproduction and exact failure marker, then set draft=false. URLs and selectors are not inferred.'}
    policy_dir.mkdir(parents=True, exist_ok=True)
    created = []
    try:
        for path, data in zip(targets, [list(groups.values()), policy]):
            with path.open('x', encoding='utf-8') as handle:
                created.append(path)
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.write('\n')
    except Exception:
        for path in created:
            path.unlink()
        raise
    return targets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repository', type=Path)
    parser.add_argument('--project', required=True, help='Registered project name')
    parser.add_argument('--policy-dir', type=Path)
    args = parser.parse_args()
    try:
        policy_dir = args.policy_dir or Settings.load().database.parent / 'policies'
        for path in bootstrap(args.repository, args.project, policy_dir):
            print(path)
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc)+'\n')


if __name__ == '__main__':
    main()
