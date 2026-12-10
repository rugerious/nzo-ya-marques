import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from handler import ADZUNA_MARKER, ADZUNA_MAX_SEARCHES, SNIPPET_REASON, make_adzuna_item, run_adzuna  # noqa: E402
from test_handler import FakeStore  # noqa: E402

NOW = datetime(2026, 12, 10, 6, 0, tzinfo=timezone.utc)


class MarkerStore(FakeStore):
    def __init__(self, items=None):
        super().__init__(items)
        self.markers = {}

    def get_marker(self, pk):
        return self.markers.get(pk)

    def set_marker(self, pk, value):
        self.markers[pk] = value


def ad(job_id, description="Join our AWS team. Terraform, Python and on-call…", **extra):
    base = {"id": job_id, "title": "Cloud Engineer", "company": {"display_name": "Acme"},
            "location": {"display_name": "Manchester, Greater Manchester"}, "salary_min": 50000,
            "salary_max": 60000, "redirect_url": f"https://www.adzuna.co.uk/jobs/land/ad/{job_id}",
            "created": "2026-12-09T08:15:00Z", "description": description}
    base.update(extra)
    return base


class FakeAdzuna:
    def __init__(self, by_keyword):
        self.by_keyword, self.calls = by_keyword, []

    def search(self, keywords, location, distance):
        self.calls.append((keywords, location, distance))
        if keywords == "boom":
            raise RuntimeError("429 Too Many Requests")
        return self.by_keyword.get(keywords, [])


class Snippets(unittest.TestCase):
    def test_quiet_snippet_is_check_not_keep(self):
        it = make_adzuna_item(ad("1"), {"keywords": {"AWS"}, "layers": {"core"}}, NOW)
        self.assertEqual(it["verdict"], "check")
        self.assertEqual(it["reasons"], [SNIPPET_REASON])

    def test_blocker_in_snippet_still_excludes(self):
        it = make_adzuna_item(ad("2", description="Must hold active SC clearance. AWS…"),
                              {"keywords": {"AWS"}, "layers": {"core"}}, NOW)
        self.assertEqual(it["verdict"], "exclude")

    def test_fields_and_ttl(self):
        it = make_adzuna_item(ad("3"), {"keywords": {"AWS"}, "layers": {"core"}}, NOW)
        self.assertEqual((it["pk"], it["source"], it["employer"], it["posted"]),
                         ("adzuna#3", "adzuna", "Acme", "2026-12-09"))
        self.assertGreater(it["ttl"], NOW.timestamp())

    def test_predicted_salary_is_dropped(self):
        it = make_adzuna_item(ad("4", salary_is_predicted="1"), {"keywords": {"AWS"}, "layers": {"core"}}, NOW)
        self.assertNotIn("salary_min", it)


class Run(unittest.TestCase):
    def test_merges_by_id_paces_calls_and_marks_the_day(self):
        client = FakeAdzuna({"AWS": [ad("1"), ad("2")], "Terraform": [ad("2")], "boom": []})
        store, sleeps = MarkerStore(), []
        s = run_adzuna(client, store, [{"keywords": "AWS"}, {"keywords": "boom"}, {"keywords": "Terraform", "layer": "half"}],
                       {"location": "Manchester", "distance_miles": 30}, NOW, sleep=sleeps.append)
        self.assertEqual((s["adzuna_calls"], s["adzuna_unique"], s["adzuna_new"]), (3, 2, 2))
        self.assertEqual(len(sleeps), 2)                       # a pause between calls, none before the first
        self.assertEqual(client.calls[0], ("AWS", "Manchester", 30))
        self.assertEqual(store.items["adzuna#2"]["keywords"], ["AWS", "Terraform"])
        self.assertEqual(store.markers[ADZUNA_MARKER], "2026-12-10")

    def test_second_run_same_day_makes_no_calls(self):
        client, store = FakeAdzuna({"AWS": [ad("1")]}), MarkerStore()
        store.markers[ADZUNA_MARKER] = "2026-12-10"
        self.assertEqual(run_adzuna(client, store, [{"keywords": "AWS"}], {}, NOW, sleep=lambda _: None),
                         {"adzuna": "already ran today"})
        self.assertEqual(client.calls, [])

    def test_known_job_is_refreshed_not_duplicated(self):
        store = MarkerStore({"adzuna#1": {"pk": "adzuna#1", "status": "open", "verdict": "check"}})
        s = run_adzuna(FakeAdzuna({"AWS": [ad("1")]}), store, [{"keywords": "AWS"}], {}, NOW, sleep=lambda _: None)
        self.assertEqual((s["adzuna_new"], s["adzuna_refreshed"]), (0, 1))

    def test_search_budget_is_capped(self):
        client = FakeAdzuna({})
        searches = [{"keywords": f"k{i}"} for i in range(ADZUNA_MAX_SEARCHES + 5)]
        run_adzuna(client, MarkerStore(), searches, {}, NOW, sleep=lambda _: None)
        self.assertEqual(len(client.calls), ADZUNA_MAX_SEARCHES)


if __name__ == "__main__":
    unittest.main(verbosity=2)
