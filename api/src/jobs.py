"""Private job radar API (owner only).

GET  /api/jobs                              every job the radar has stored, without descriptions
POST /api/jobs/{source}/{job_id}/applied    body {"applied": true|false}: mark or unmark as applied
POST /api/mute                              body {"employer": "...", "muted": true|false}

Relevance: the skills are the keywords of the radar's own search list (SSM, private).
Each job gets the skills its title and description actually mention; a job that
mentions none is "off target". Like muting, this happens on read.

Muting happens when jobs are read, not when they are stored: nothing is deleted,
and a mute or unmute shows up on the next page load. The muted employers live in
the radar's own table (item meta#mute), never in this public repo.

API Gateway's JWT authorizer has already verified the Cognito ID token. This
code adds the second check: only the "owner" group may see or change jobs.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from decimal import Decimal

from me import groups_from

_terms_cache: dict[str, list[tuple[str, re.Pattern]]] = {}

LIST_FIELDS = ["pk", "source", "title", "employer", "location", "salary_min", "salary_max", "url",
               "posted", "expires", "verdict", "reasons", "status", "applied_at", "first_seen", "layers",
               "fit_score", "fit"]
SOURCES = {"reed", "adzuna"}
JOB_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
MUTE_PK = "meta#mute"
# Generic, so they can live in code: titles like these are course sellers, not jobs.
MUTED_TITLE_PHRASES = ("no experience needed", "no experience required")


# ---------- helpers ----------

def response(status: int, body) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body, default=_plain),
    }


def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, set):
        return sorted(value)
    raise TypeError(f"not JSON serialisable: {type(value)}")


def claims_of(event: dict) -> dict:
    return (event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims")) or {}


def is_owner(event: dict) -> bool:
    claims = claims_of(event)
    return bool(claims.get("sub")) and "owner" in groups_from(claims.get("cognito:groups"))


def shape(item: dict) -> dict:
    """What the private page needs for one job; the long description stays in the table."""
    out = {k: item[k] for k in LIST_FIELDS if k in item}
    out["source"] = out.get("source") or out.get("pk", "").split("#", 1)[0]
    out["id"] = out.get("pk", "").split("#", 1)[-1]
    return out


# ---------- the two operations (table injected, so they test without AWS) ----------

def norm(text) -> str:
    return " ".join(str(text or "").lower().split())


def mute_reason(job: dict, employers: set[str]) -> str | None:
    if norm(job.get("employer")) in employers:
        return f"employer muted: {job.get('employer')}"
    title = norm(job.get("title"))
    for phrase in MUTED_TITLE_PHRASES:
        if phrase in title:
            return f'title says "{phrase}"'
    return None


def skill_terms(config: dict) -> list[tuple[str, re.Pattern]]:
    """One pattern per search keyword phrase, matched as whole words, any case."""
    seen, terms = set(), []
    for s in config.get("searches", []):
        phrase = " ".join(str(s.get("keywords", "")).split())
        if phrase and phrase.lower() not in seen:
            seen.add(phrase.lower())
            words = r"\s+".join(re.escape(w) for w in phrase.split())
            terms.append((phrase, re.compile(rf"(?<![\w-]){words}(?![\w-])", re.IGNORECASE)))
    return terms


def load_terms(ssm=None) -> list[tuple[str, re.Pattern]]:
    """Skill terms from the search list in SSM; empty (relevance off) if it cannot be read."""
    if "terms" not in _terms_cache:
        try:
            if ssm is None:
                import boto3
                ssm = boto3.client("ssm")
            raw = ssm.get_parameter(Name=os.environ["SEARCHES_PARAM"])["Parameter"]["Value"]
            _terms_cache["terms"] = skill_terms(json.loads(raw))
        except Exception as exc:  # relevance is a nicety: never break the list over it
            print(f"relevance off: {exc}")
            return []
    return _terms_cache["terms"]


def skills_in(text: str, terms) -> list[str]:
    # A plain substring test (fast, in C) rules out most terms before any regex runs.
    low = text.lower()
    return [phrase for phrase, rx in terms if phrase.lower().split()[0] in low and rx.search(text)]


SCAN_SEGMENTS = 4  # parallel scan: four readers instead of one, same items


def scan_all(table, **kwargs) -> list[dict]:
    """Every item, read by SCAN_SEGMENTS workers in parallel, each following its own pages."""
    from concurrent.futures import ThreadPoolExecutor

    def segment(n: int) -> list[dict]:
        args, items = dict(kwargs, Segment=n, TotalSegments=SCAN_SEGMENTS), []
        while True:
            page = table.scan(**args)
            items.extend(page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                return items
            args["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    with ThreadPoolExecutor(max_workers=SCAN_SEGMENTS) as pool:
        return [it for part in pool.map(segment, range(SCAN_SEGMENTS)) for it in part]


def list_jobs(table, terms=None) -> list[dict]:
    terms = terms or []
    fields = LIST_FIELDS + ["employers"] + (["description"] if terms else [])  # "employers": meta#mute only
    names = {f"#f{i}": f for i, f in enumerate(fields)}
    jobs, employers = [], set()
    for it in scan_all(table, ProjectionExpression=", ".join(names), ExpressionAttributeNames=names):
        pk = it.get("pk", "")
        if pk == MUTE_PK:
            employers = {norm(e) for e in it.get("employers", [])}
        elif not pk.startswith("meta#"):
            job = shape(it)
            if terms:
                job["skills"] = skills_in(f"{it.get('title', '')}\n{it.get('description', '')}", terms)
            jobs.append(job)
    for job in jobs:
        reason = mute_reason(job, employers)
        if reason:
            job["muted"] = reason
    jobs.sort(key=lambda j: (j.get("posted") or j.get("first_seen") or ""), reverse=True)
    return jobs


def set_muted(table, employer: str, muted: bool) -> None:
    """Employers are kept as a DynamoDB string set: ADD and DELETE are atomic and idempotent."""
    table.update_item(
        Key={"pk": MUTE_PK},
        UpdateExpression=("ADD" if muted else "DELETE") + " employers :e",
        ExpressionAttributeValues={":e": {norm(employer)}},
    )


def set_applied(table, source: str, job_id: str, applied: bool, now: datetime) -> dict:
    key = {"pk": f"{source}#{job_id}"}
    if applied:
        update = {"UpdateExpression": "SET #st = :applied, applied_at = :at",
                  "ExpressionAttributeValues": {":applied": "applied", ":at": now.isoformat()}}
    else:
        update = {"UpdateExpression": "SET #st = :open REMOVE applied_at",
                  "ExpressionAttributeValues": {":open": "open"}}
    result = table.update_item(
        Key=key,
        ConditionExpression="attribute_exists(pk)",  # never create a job out of thin air
        ExpressionAttributeNames={"#st": "status"},
        ReturnValues="ALL_NEW",
        **update,
    )
    return shape(result["Attributes"])


# ---------- Lambda ----------

def route(event: dict, table, now: datetime | None = None) -> dict:
    if not is_owner(event):
        return response(403, {"message": "Only the owner can see the job radar."})
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    params = event.get("pathParameters") or {}

    if method == "GET" and not params:
        return response(200, {"jobs": list_jobs(table, load_terms())})

    if method == "POST" and event.get("rawPath", "").rstrip("/").endswith("/api/mute"):
        try:
            body = json.loads(event.get("body") or "{}")
        except json.JSONDecodeError:
            return response(400, {"message": "Body must be JSON."})
        employer = norm(body.get("employer"))
        if not employer or len(employer) > 120 or not isinstance(body.get("muted"), bool):
            return response(400, {"message": 'Send {"employer": "...", "muted": true|false}.'})
        set_muted(table, employer, body["muted"])
        return response(200, {"employer": employer, "muted": body["muted"]})

    if method == "POST":
        source, job_id = params.get("source", ""), params.get("job_id", "")
        if source not in SOURCES or not JOB_ID.match(job_id):
            return response(400, {"message": "Unknown job."})
        try:
            body = json.loads(event.get("body") or "{}")
        except json.JSONDecodeError:
            return response(400, {"message": "Body must be JSON."})
        if not isinstance(body.get("applied"), bool):
            return response(400, {"message": 'Send {"applied": true} or {"applied": false}.'})
        try:
            job = set_applied(table, source, job_id, body["applied"], now or datetime.now(timezone.utc))
        except Exception as exc:  # ConditionalCheckFailed when the job does not exist
            if "ConditionalCheckFailed" in type(exc).__name__ or "ConditionalCheckFailed" in str(exc):
                return response(404, {"message": "Job not found."})
            raise
        return response(200, {"job": job})

    return response(405, {"message": "Method not allowed."})


def handler(event, context):
    import boto3
    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return route(event, table)
