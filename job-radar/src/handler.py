"""Job radar Lambda: hunt on Reed (and once a day on Adzuna), sieve, store, expire.

Runs every 3 hours (EventBridge Scheduler). One run:
  1. Load the search list (private, from SSM) and the Reed API key (SSM SecureString).
  2. Run every search; merge results by job id (one job can match many keywords).
  3. New jobs: fetch the full description, run the sieve, store.
     Known jobs: refresh last_seen and the keywords that matched.
  4. Mark open jobs whose expiration date has passed as expired.
  5. Once a day, if Adzuna keys exist in SSM: the same searches on Adzuna.
     Adzuna only shares a snippet of each ad, so a snippet with no blocking
     signal becomes "check", never "keep".
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import date, datetime, timedelta, timezone

from sieve import Verdict, classify

log = logging.getLogger()
log.setLevel(logging.INFO)

SOURCE = "reed"
TTL_AFTER_EXPIRY_DAYS = 180  # keep history long enough for the market watches

ADZUNA = "adzuna"
ADZUNA_MARKER = "meta#adzuna-last-run"
ADZUNA_MAX_SEARCHES = 30      # free key: about 2,500 calls a month, so one page per search, once a day
ADZUNA_PAUSE_SECONDS = 2.6    # free key: 25 calls a minute
ADZUNA_TTL_DAYS = 90          # Adzuna gives no closing date
SNIPPET_REASON = "Adzuna shares only the start of the ad: open it and check for vetting before applying"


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

    def get_marker(self, pk: str) -> str | None:
        return self.t.get_item(Key={"pk": pk}).get("Item", {}).get("value")

    def set_marker(self, pk: str, value: str) -> None:
        self.t.put_item(Item={"pk": pk, "value": value})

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
    store = DynamoStore(table)
    summary = run(ReedClient(api_key), store, config["searches"], config.get("defaults", {}))

    adzuna_param = os.environ.get("ADZUNA_KEYS_PARAM")
    if adzuna_param:
        try:
            keys = json.loads(ssm.get_parameter(Name=adzuna_param, WithDecryption=True)["Parameter"]["Value"])
        except ssm.exceptions.ParameterNotFound:
            keys = None  # no Adzuna keys yet: Reed alone
        if keys:
            from adzuna import AdzunaClient
            summary.update(run_adzuna(AdzunaClient(keys["app_id"], keys["app_key"]), store,
                                      config["searches"], config.get("defaults", {})))
    return summary


# ---------- Adzuna: once a day, snippets only ----------

def parse_iso(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def make_adzuna_item(job: dict, matched: dict, now: datetime) -> dict:
    snippet = job.get("description") or ""
    result = classify(snippet)
    verdict, reasons = result.verdict, list(result.reasons)
    if verdict == Verdict.KEEP:  # nothing seen, but most of the ad was not seen either
        verdict, reasons = Verdict.CHECK, [SNIPPET_REASON]
    ttl_day = now.date() + timedelta(days=ADZUNA_TTL_DAYS)
    item = {
        "pk": f"{ADZUNA}#{job['id']}",
        "source": ADZUNA,
        "title": job.get("title", ""),
        "employer": (job.get("company") or {}).get("display_name", ""),
        "location": (job.get("location") or {}).get("display_name", ""),
        "salary_min": job.get("salary_min"),
        "salary_max": job.get("salary_max"),
        "url": job.get("redirect_url", ""),
        "posted": str(parse_iso(job.get("created")) or ""),
        "expires": "",
        "verdict": verdict.value,
        "reasons": reasons,
        "keywords": sorted(matched["keywords"]),
        "layers": sorted(matched["layers"]),
        "description": snippet,
        "status": "open",
        "first_seen": now.isoformat(),
        "last_seen": now.isoformat(),
        "ttl": int(datetime(ttl_day.year, ttl_day.month, ttl_day.day, tzinfo=timezone.utc).timestamp()),
    }
    if job.get("salary_is_predicted") in ("1", 1, True):
        item.pop("salary_min", None)
        item.pop("salary_max", None)  # Adzuna's guess, not the employer's figure
    return {k: v for k, v in item.items() if v is not None}


def run_adzuna(client, store, searches: list[dict], defaults: dict, now: datetime | None = None,
               sleep=time.sleep) -> dict:
    now = now or datetime.now(timezone.utc)
    today = now.date().isoformat()
    if store.get_marker(ADZUNA_MARKER) == today:
        return {"adzuna": "already ran today"}

    found: dict[str, dict] = {}
    calls = 0
    for s in searches[:ADZUNA_MAX_SEARCHES]:
        if calls:
            sleep(ADZUNA_PAUSE_SECONDS)
        calls += 1
        location = s.get("location", defaults.get("location"))
        distance = s.get("distance_miles", defaults.get("distance_miles", 30))
        try:
            results = client.search(s["keywords"], location, distance)
        except Exception as exc:
            log.warning("adzuna search failed for %r: %s", s["keywords"], exc)
            continue
        for job in results:
            entry = found.setdefault(str(job["id"]), {"job": job, "keywords": set(), "layers": set()})
            entry["keywords"].add(s["keywords"])
            entry["layers"].add(s.get("layer", "core"))

    new = refreshed = 0
    for job_id, entry in found.items():
        pk = f"{ADZUNA}#{job_id}"
        if store.exists(pk):
            store.touch(pk, now.isoformat(), sorted(entry["keywords"]), sorted(entry["layers"]))
            refreshed += 1
        else:
            store.put_new(make_adzuna_item(entry["job"], entry, now))
            new += 1

    store.set_marker(ADZUNA_MARKER, today)
    summary = {"adzuna_calls": calls, "adzuna_unique": len(found), "adzuna_new": new, "adzuna_refreshed": refreshed}
    log.info(json.dumps(summary))
    return summary
