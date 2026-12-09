"""Job radar Lambda: hunt on Reed, sieve, store, expire.

Runs every 3 hours (EventBridge Scheduler). One run:
  1. Load the search list (private, from SSM) and the Reed API key (SSM SecureString).
  2. Run every search; merge results by job id (one job can match many keywords).
  3. New jobs: fetch the full description, run the sieve, store.
     Known jobs: refresh last_seen and the keywords that matched.
  4. Mark open jobs whose expiration date has passed as expired.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, timedelta, timezone

from sieve import classify

log = logging.getLogger()
log.setLevel(logging.INFO)

SOURCE = "reed"
TTL_AFTER_EXPIRY_DAYS = 180  # keep history long enough for the market watches


# ---------- helpers ----------

def parse_reed_date(value: str | None) -> date | None:
    """Reed dates come as dd/mm/yyyy."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%d/%m/%Y").date()
    except ValueError:
        return None


def make_item(summary: dict, detail: dict, matched: dict, now: datetime) -> dict:
    description = detail.get("jobDescription") or summary.get("jobDescription") or ""
    result = classify(description)
    expires = parse_reed_date(detail.get("expirationDate") or summary.get("expirationDate"))
    item = {
        "pk": f"{SOURCE}#{summary['jobId']}",
        "source": SOURCE,
        "title": summary.get("jobTitle", ""),
        "employer": summary.get("employerName", ""),
        "location": summary.get("locationName", ""),
        "salary_min": summary.get("minimumSalary"),
        "salary_max": summary.get("maximumSalary"),
        "url": summary.get("jobUrl", ""),
        "posted": str(parse_reed_date(summary.get("date")) or ""),
        "expires": str(expires or ""),
        "verdict": result.verdict.value,
        "reasons": result.reasons,
        "keywords": sorted(matched["keywords"]),
        "layers": sorted(matched["layers"]),
        "description": description,
        "status": "open",
        "first_seen": now.isoformat(),
        "last_seen": now.isoformat(),
    }
    if expires:
        ttl_day = expires + timedelta(days=TTL_AFTER_EXPIRY_DAYS)
        item["ttl"] = int(datetime(ttl_day.year, ttl_day.month, ttl_day.day, tzinfo=timezone.utc).timestamp())
    return {k: v for k, v in item.items() if v is not None}


# ---------- the run ----------

def run(client, store, searches: list[dict], defaults: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    found: dict[int, dict] = {}

    for s in searches:
        location = s.get("location", defaults.get("location"))
        distance = s.get("distance_miles", defaults.get("distance_miles", 30))
        try:
            results = client.search(s["keywords"], location, distance)
        except Exception as exc:  # one bad search must not kill the run
            log.warning("search failed for %r: %s", s["keywords"], exc)
            continue
        for job in results:
            entry = found.setdefault(job["jobId"], {"summary": job, "keywords": set(), "layers": set()})
            entry["keywords"].add(s["keywords"])
            entry["layers"].add(s.get("layer", "core"))

    new, refreshed, failed = 0, 0, 0
    for job_id, entry in found.items():
        pk = f"{SOURCE}#{job_id}"
        if store.exists(pk):
            store.touch(pk, now.isoformat(), sorted(entry["keywords"]), sorted(entry["layers"]))
            refreshed += 1
            continue
        try:
            detail = client.details(job_id)
        except Exception as exc:
            log.warning("details failed for %s: %s", job_id, exc)
            failed += 1
            continue
        store.put_new(make_item(entry["summary"], detail, entry, now))
        new += 1

    expired = store.expire_before(now.date().isoformat())

    summary = {"searches": len(searches), "unique_jobs": len(found), "new": new,
               "refreshed": refreshed, "failed": failed, "expired": expired}
    log.info(json.dumps(summary))
    return summary


# ---------- AWS wiring ----------

class DynamoStore:
    def __init__(self, table):
        self.t = table

    def exists(self, pk: str) -> bool:
        return "Item" in self.t.get_item(Key={"pk": pk}, ProjectionExpression="pk")

    def put_new(self, item: dict) -> None:
        from decimal import Decimal
        clean = {k: (Decimal(str(v)) if isinstance(v, float) else v) for k, v in item.items()}
        try:
            self.t.put_item(Item=clean, ConditionExpression="attribute_not_exists(pk)")
        except self.t.meta.client.exceptions.ConditionalCheckFailedException:
            pass  # another run stored it first

    def touch(self, pk: str, seen: str, keywords: list[str], layers: list[str]) -> None:
        self.t.update_item(
            Key={"pk": pk},
            UpdateExpression="SET last_seen = :s, keywords = :k, layers = :l",
            ExpressionAttributeValues={":s": seen, ":k": keywords, ":l": layers},
        )

    def expire_before(self, today: str) -> int:
        """Open jobs whose expiry date is before today become expired."""
        count, kwargs = 0, {
            "FilterExpression": "#st = :open AND expires < :today AND expires <> :empty",
            "ExpressionAttributeNames": {"#st": "status"},
            "ExpressionAttributeValues": {":open": "open", ":today": today, ":empty": ""},
            "ProjectionExpression": "pk",
        }
        while True:
            page = self.t.scan(**kwargs)
            for it in page.get("Items", []):
                self.t.update_item(Key={"pk": it["pk"]}, UpdateExpression="SET #st = :exp",
                                   ExpressionAttributeNames={"#st": "status"},
                                   ExpressionAttributeValues={":exp": "expired"})
                count += 1
            if "LastEvaluatedKey" not in page:
                return count
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def lambda_handler(event, context):
    import boto3
    from reed import ReedClient

    ssm = boto3.client("ssm")
    api_key = ssm.get_parameter(Name=os.environ["REED_KEY_PARAM"], WithDecryption=True)["Parameter"]["Value"]
    config = json.loads(ssm.get_parameter(Name=os.environ["SEARCHES_PARAM"])["Parameter"]["Value"])

    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return run(ReedClient(api_key), DynamoStore(table), config["searches"], config.get("defaults", {}))
