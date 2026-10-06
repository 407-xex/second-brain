import unittest
from dashboard.progress import Progress


class ProgressTests(unittest.TestCase):
    def test_requests_are_isolated_and_snapshots_are_copies(self):
        old, new = Progress(), Progress()
        old.update('old result')
        self.assertNotEqual(old.snapshot()[1],new.snapshot()[1])
        snapshot = new.snapshot()[1]
        snapshot.clear()
        self.assertTrue(new.snapshot()[1])
        new.update('search')
        new.update('search')
        self.assertEqual(len(new.snapshot()[1]),2)
