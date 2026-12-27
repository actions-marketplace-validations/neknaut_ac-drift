import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "benchmark"))

import run as benchmark  # noqa: E402

# Mistakes we know about. Fixing one, or making a new one, must be a visible change here.
KNOWN = [
    "wrong   limit moved by one, tests already updated: rejects shorter passwords",
    "missed  hard: value computed from a constant: test_free_shipping_limit",
    "missed  hard: other words than the criteria: test_anonymous_purchase",
    "missed  hard: a condition was added: test_members_get_free_returns",
]


class BenchmarkTests(unittest.TestCase):
    def test_only_known_mistakes(self):
        self.assertEqual(benchmark.measure()[3], KNOWN)
