import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import sieve_check  # noqa: E402


class SieveCheck(unittest.TestCase):
    def test_flatten_dynamodb_json(self):
        it = sieve_check.flatten({"pk": {"S": "reed#1"}, "reasons": {"L": [{"S": "a"}, {"S": "b"}]}, "salary_min": {"N": "5"}})
        self.assertEqual(it, {"pk": "reed#1", "reasons": ["a", "b"], "salary_min": "5"})

    def test_sample_is_stratified_and_skips_noise(self):
        items = ([{"pk": f"reed#{i}", "verdict": "keep", "status": "open"} for i in range(80)]
                 + [{"pk": f"reed#c{i}", "verdict": "check", "status": "open"} for i in range(5)]
                 + [{"pk": f"reed#x{i}", "verdict": "exclude", "status": "expired"} for i in range(30)]
                 + [{"pk": "meta#adzuna-last-run", "value": "x"}])
        picked = sieve_check.sample(items)
        by = {v: sum(1 for p in picked if p["verdict"] == v) for v in sieve_check.VERDICTS}
        self.assertEqual(by, {"keep": 60, "check": 5, "exclude": 0})
        self.assertEqual(picked, sieve_check.sample(items))  # same seed, same sample

    def test_score_counts_the_costly_mistakes(self):
        rows = [{"verdict": "keep", "mine": "keep", "url": "a"}, {"verdict": "keep", "mine": "Exclude ", "url": "b"},
                {"verdict": "exclude", "mine": "keep", "url": "c"}, {"verdict": "check", "mine": "", "url": "d"}]
        s = sieve_check.score(rows)
        self.assertEqual((s["judged"], s["agreement"], s["false_keep"], s["false_exclude"]), (3, 0.333, ["b"], ["c"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
