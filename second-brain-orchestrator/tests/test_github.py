import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from app.github import GitHub


class GitHubTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.com')
        (self.path / 'app.txt').write_text('old')
        self.git('add', '.')
        self.git('commit', '-m', 'initial')
        self.git('tag', 'v7.0.0')
        self.git('remote', 'add', 'origin', 'https://github.com/example/project.git')
        database = Mock()
        database.projects.return_value = [{'name': 'project', 'path': str(self.path)}]
        self.manager = GitHub(database)
        command = self.manager.command

        def local_command(*args, **kwargs):
            if args[:2] == ('git', 'fetch'):
                return ''
            return command(*args, **kwargs)
        self.manager.command = local_command

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.path, stderr=subprocess.DEVNULL).decode().strip()

    def test_restore_backs_up_tracked_and_untracked_changes(self):
        (self.path / 'app.txt').write_text('new')
        (self.path / 'notes.txt').write_text('keep me')
        result = self.manager.run('project', 'restore', version='v7')
        self.assertEqual((self.path / 'app.txt').read_text(), 'old')
        self.assertEqual(self.git('show', result['backup_stash'] + ':app.txt'), 'new')
        self.assertEqual(self.git('show', result['backup_stash'] + '^3:notes.txt'), 'keep me')
        self.assertEqual(self.git('diff', 'v7.0.0'), '')

    def test_publish_failure_keeps_commit_but_removes_new_tag(self):
        original = self.manager.command
        def command(*args, **kwargs):
            if args[0] == 'gh':
                return ''
            if args[:2] == ('git', 'push'):
                raise ValueError('push rejected')
            return original(*args, **kwargs)
        self.manager.command = command
        (self.path / 'app.txt').write_text('new')
        with self.assertRaisesRegex(ValueError, 'push rejected'):
            self.manager.run('project', 'publish', version='v9')
        self.assertEqual(self.git('show', 'HEAD:app.txt'), 'new')
        self.assertEqual(self.git('tag', '--list', 'v9.0.0'), '')

    def test_chat_mutations_require_explicit_single_project_command(self):
        self.manager.run = Mock(return_value={'message': 'done'})
        self.assertIsNone(self.manager.chat('v7으로 돌려줘라고 하면 어떻게 돼?', ['project']))
        self.assertIsNone(self.manager.chat('v9으로 올려줘 하지마', ['project']))
        self.manager.chat('v7으로 돌려줘', ['project', 'other'])
        self.manager.run.assert_not_called()
        self.manager.chat('v7으로 돌려줘', ['project'])
        self.manager.run.assert_called_once_with('project', 'restore', version='v7')

    def test_rejects_non_github_repository(self):
        for repo in ('--upload-pack=evil', 'https://evil.example/a/b', '../project'):
            with self.assertRaises(ValueError):
                self.manager.repository(repo)


if __name__ == '__main__':
    unittest.main()
