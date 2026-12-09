import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from handler import make_item, parse_reed_date, run  # noqa: E402

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)


def job(job_id, title="Cloud Engineer", expires="31/12/2026"):
    return {"jobId": job_id, "jobTitle": title, "employerName": "Acme", "locationName": "Manchester",
            "minimumSalary": 50000.0, "maximumSalary": 60000.0, "jobUrl": f"https://reed.co.uk/{job_id}",
            "date": "08/12/2026", "expirationDate": expires, "jobDescription": "short…"}


class FakeClient:
    def __init__(self, by_keyword, descriptions):
        self.by_keyword, self.descriptions = by_keyword, descriptions
        self.detail_calls, self.search_calls = [], []

    def search(self, keywords, location, distance):
        self.search_calls.append((keywords, location, distance))
        if keywords == "boom":
            raise RuntimeError("API down")
        return self.by_keyword.get(keywords, [])

    def details(self, job_id):
        self.detail_calls.append(job_id)
        return {"jobDescription": self.descriptions[job_id], "expirationDate": None}


class FakeStore:
    def __init__(self, items=None):
        self.items = dict(items or {})

    def exists(self, pk):
        return pk in self.items

    def put_new(self, item):
        self.items.setdefault(item["pk"], item)

    def touch(self, pk, seen, keywords, layers):
        self.items[pk].update(last_seen=seen, keywords=keywords, layers=layers)

    def expire_before(self, today):
        n = 0
        for it in self.items.values():
            if it["status"] == "open" and it.get("expires") and it["expires"] < today:
                it["status"] = "expired"
                n += 1
        return n


class RunTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient(
            by_keyword={
                "AWS": [job(1), job(2, "Systems Engineer")],
                "Terraform": [job(1)],          # same job, second keyword
                "Kubernetes": [job(3, "Network Engineer")],
            },
            descriptions={
                1: "Build AWS landing zones in Terraform. Right to work in the UK.",
                2: "You must be a UK national and hold SC clearance.",
                3: "Network Engineer running AWS VPCs and Transit Gateway.",
            },
        )
        self.searches = [
            {"keywords": "AWS", "layer": "core"},
            {"keywords": "Terraform", "layer": "core"},
            {"keywords": "Kubernetes", "layer": "half"},
            {"keywords": "remote AWS", "layer": "core", "location": None},
        ]

    def test_dedupes_and_sieves_with_full_description(self):
        store = FakeStore()
        s = run(self.client, store, self.searches, {"location": "Manchester", "distance_miles": 30}, NOW)
        self.assertEqual(s["unique_jobs"], 3)
        self.assertEqual(s["new"], 3)
        self.assertEqual(sorted(self.client.detail_calls), [1, 2, 3])  # one detail call per job
        self.assertEqual(store.items["reed#1"]["keywords"], ["AWS", "Terraform"])
        self.assertEqual(store.items["reed#1"]["verdict"], "keep")
        self.assertEqual(store.items["reed#2"]["verdict"], "exclude")
        self.assertEqual(store.items["reed#3"]["verdict"], "keep")  # "wrong" title, right content
        self.assertEqual(store.items["reed#3"]["layers"], ["half"])

    def test_known_jobs_are_not_fetched_again(self):
        store = FakeStore()
        run(self.client, store, self.searches, {}, NOW)
        self.client.detail_calls.clear()
        s = run(self.client, store, self.searches, {}, NOW)
        self.assertEqual(s["new"], 0)
        self.assertEqual(s["refreshed"], 3)
        self.assertEqual(self.client.detail_calls, [])

    def test_remote_search_goes_nationwide(self):
        run(self.client, FakeStore(), self.searches, {"location": "Manchester", "distance_miles": 30}, NOW)
        self.assertIn(("remote AWS", None, 30), self.client.search_calls)
        self.assertIn(("AWS", "Manchester", 30), self.client.search_calls)

    def test_one_failing_search_does_not_stop_the_run(self):
        s = run(self.client, FakeStore(), [{"keywords": "boom"}] + self.searches, {}, NOW)
        self.assertEqual(s["new"], 3)

    def test_past_expiry_marks_job_expired(self):
        old = make_item(job(9, expires="01/12/2026"), {"jobDescription": "AWS"},
                        {"keywords": {"AWS"}, "layers": {"core"}}, NOW)
        store = FakeStore({old["pk"]: old})
        s = run(self.client, store, [], {}, NOW)
        self.assertEqual(s["expired"], 1)
        self.assertEqual(store.items["reed#9"]["status"], "expired")

    def test_reed_dates(self):
        self.assertEqual(str(parse_reed_date("31/12/2026")), "2026-12-31")
        self.assertIsNone(parse_reed_date("nonsense"))
        self.assertIsNone(parse_reed_date(None))

    def test_example_config_is_valid(self):
        cfg = json.loads((ROOT / "config" / "searches.example.json").read_text())
        self.assertEqual({s["layer"] for s in cfg["searches"]}, {"core", "half", "stretch"})
        self.assertTrue(all(s["keywords"] for s in cfg["searches"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
