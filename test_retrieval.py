import unittest

import numpy as np

from storage.retrieval import relevant_indices


class RetrievalTests(unittest.TestCase):
    def test_count_depends_on_relevance(self):
        self.assertEqual(relevant_indices(np.array([.8, .3, .1])).tolist(), [0])
        self.assertEqual(len(relevant_indices(np.array([.8] * 20 + [.1]))), 20)

    def test_no_unrelated_fallback(self):
        self.assertEqual(relevant_indices(np.array([.1, -.2])).tolist(), [])
        self.assertEqual(relevant_indices(np.array([])).tolist(), [])

    def test_explicit_scope_includes_low_scoring_sections(self):
        self.assertEqual(set(relevant_indices(np.array([.9, .1, .8]), [0, 1], True)), {0, 1})


if __name__ == "__main__":
    unittest.main()
