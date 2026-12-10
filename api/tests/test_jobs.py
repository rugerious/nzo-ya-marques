import json
import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import jobs  # noqa: E402

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)


class ConditionalCheckFailedException(Exception):
    pass


class FakeTable:
    """Just enough of a DynamoDB Table: scan with pages, conditional update."""

    def __init__(self, items, page_size=2):
        self.items = {i["pk"]: dict(i) for i in items}
        self.page_size = page_size
        self.scans = []

    def scan(self, **kw):
        self.scans.append(kw)
        keys = sorted(self.items)
        start = keys.index(kw["ExclusiveStartKey"]["pk"]) + 1 if "ExclusiveStartKey" in kw else 0
        chunk = keys[start:start + self.page_size]
        names = kw["ExpressionAttributeNames"].values()
        page = {"Items": [{k: v for k, v in self.items[pk].items() if k in names} for pk in chunk]}
        if start + self.page_size < len(keys):
            page["LastEvaluatedKey"] = {"pk": chunk[-1]}
        return page

    def update_item(self, Key, ConditionExpression, ExpressionAttributeNames, ReturnValues,
                    UpdateExpression, ExpressionAttributeValues):
        it = self.items.get(Key["pk"])
        if it is None:
            raise ConditionalCheckFailedException("The conditional request failed")
        if ":applied" in ExpressionAttributeValues:
            it.update(status="applied", applied_at=ExpressionAttributeValues[":at"])
        else:
            it["status"] = "open"
            it.pop("applied_at", None)
        return {"Attributes": dict(it)}


def item(pk, posted, verdict="keep", **extra):
    base = {"pk": pk, "source": pk.split("#")[0], "title": "Cloud Engineer", "employer": "Acme",
            "location": "Manchester", "salary_min": Decimal("50000"), "salary_max": Decimal("60000.5"),
            "url": "https://example.com", "posted": posted, "verdict": verdict, "reasons": ["no blocking signal found"],
            "status": "open", "description": "x" * 5000}
    base.update(extra)
    return base


def event(method="GET", groups="[owner eu-west-2_x_Google]", params=None, body=None, sub="abc"):
    claims = {"sub": sub, "cognito:groups": groups} if sub else {}
    return {"requestContext": {"http": {"method": method}, "authorizer": {"jwt": {"claims": claims}}},
            "pathParameters": params, "body": body}


class Access(unittest.TestCase):
    def test_family_member_gets_403(self):
        r = jobs.route(event(groups="[family]"), FakeTable([]))
        self.assertEqual(r["statusCode"], 403)

    def test_no_groups_gets_403(self):
        self.assertEqual(jobs.route(event(groups=None), FakeTable([]))["statusCode"], 403)

    def test_no_claims_gets_403(self):
        self.assertEqual(jobs.route(event(sub=None), FakeTable([]))["statusCode"], 403)


class ListJobs(unittest.TestCase):
    def test_all_pages_newest_first_without_description(self):
        table = FakeTable([item("reed#1", "2026-12-01"), item("reed#2", "2026-12-09"),
                           item("adzuna#3", "2026-12-05", verdict="check")])
        r = jobs.route(event(), table)
        self.assertEqual(r["statusCode"], 200)
        body = json.loads(r["body"])
        self.assertEqual([j["id"] for j in body["jobs"]], ["2", "3", "1"])
        self.assertNotIn("description", r["body"])
        self.assertEqual(body["jobs"][0]["salary_min"], 50000)
        self.assertEqual(body["jobs"][0]["salary_max"], 60000.5)
        self.assertEqual(body["jobs"][1]["source"], "adzuna")
        self.assertEqual(len(table.scans), 2)  # followed the second page

    def test_bookkeeping_items_are_not_jobs(self):
        table = FakeTable([item("reed#1", "2026-12-01"), {"pk": "meta#adzuna-last-run", "value": "2026-12-10"}])
        self.assertEqual([j["id"] for j in jobs.list_jobs(table)], ["1"])

    def test_projection_names_are_placeholders(self):
        table = FakeTable([item("reed#1", "2026-12-01")])
        jobs.list_jobs(table)
        expr = table.scans[0]["ProjectionExpression"]
        self.assertTrue(all(p.strip().startswith("#") for p in expr.split(",")))  # "status" is a reserved word


class Applied(unittest.TestCase):
    def test_mark_and_unmark(self):
        table = FakeTable([item("reed#42", "2026-12-01")])
        r = jobs.route(event("POST", params={"source": "reed", "job_id": "42"}, body='{"applied": true}'), table, NOW)
        self.assertEqual(r["statusCode"], 200)
        job = json.loads(r["body"])["job"]
        self.assertEqual((job["status"], job["applied_at"]), ("applied", NOW.isoformat()))
        r = jobs.route(event("POST", params={"source": "reed", "job_id": "42"}, body='{"applied": false}'), table, NOW)
        job = json.loads(r["body"])["job"]
        self.assertEqual(job["status"], "open")
        self.assertNotIn("applied_at", job)

    def test_unknown_job_is_404(self):
        r = jobs.route(event("POST", params={"source": "reed", "job_id": "999"}, body='{"applied": true}'),
                       FakeTable([]), NOW)
        self.assertEqual(r["statusCode"], 404)

    def test_bad_input_is_400(self):
        cases = [({"source": "indeed", "job_id": "1"}, '{"applied": true}'),
                 ({"source": "reed", "job_id": "../x"}, '{"applied": true}'),
                 ({"source": "reed", "job_id": "1"}, 'not json'),
                 ({"source": "reed", "job_id": "1"}, '{"applied": "yes"}')]
        for params, body in cases:
            with self.subTest(params=params, body=body):
                r = jobs.route(event("POST", params=params, body=body), FakeTable([item("reed#1", "x")]), NOW)
                self.assertEqual(r["statusCode"], 400)

    def test_other_methods_are_405(self):
        self.assertEqual(jobs.route(event("DELETE", params={"source": "reed", "job_id": "1"}), FakeTable([]))["statusCode"], 405)


if __name__ == "__main__":
    unittest.main(verbosity=2)
