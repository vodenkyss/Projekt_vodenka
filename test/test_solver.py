# Autor: Martin Vodenka
# Školní projekt - Testy plánovače služeb (SPŠE Ječná)

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from solver import build_slots, generate_prefixes, preflight_check


def load_scenario(filename):
    path = os.path.join(os.path.dirname(__file__), "..", "data", filename)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


class TestSolver(unittest.TestCase):
    def test_vo1_completeness(self):
        # Na Po a Ut mohou být 2 možné kombinace na den (A/B nebo B/A) -> 2 * 2 = 4 řešení
        data = load_scenario("vo1.json")
        slots = build_slots(data)
        self.assertEqual(preflight_check(data, slots), [])
        all_solutions = generate_prefixes(data, slots, split_depth=len(slots))
        self.assertEqual(len(all_solutions), 4)

    def test_r5x_preflight_detects_shortage(self):
        data = load_scenario("r5x.json")
        slots = build_slots(data)
        errors = preflight_check(data, slots)
        self.assertTrue(len(errors) >= 1)
        self.assertIn("Pa", errors[0])

    def test_vu3_has_valid_prefix(self):
        data = load_scenario("vu3.json")
        slots = build_slots(data)
        self.assertEqual(preflight_check(data, slots), [])
        prefixes = generate_prefixes(data, slots, split_depth=2)
        self.assertTrue(len(prefixes) > 0)


if __name__ == "__main__":
    unittest.main()