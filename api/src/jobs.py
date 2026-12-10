"""Private job radar API (owner only).

GET  /api/jobs                              every job the radar has stored, without descriptions
POST /api/jobs/{source}/{job_id}/applied    body {"applied": true|false}: mark or unmark as applied
POST /api/mute                              body {"employer": "...", "muted": true|false}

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

LIST_FIELDS = ["pk", "source", "title", "employer", "location", "salary_min", "salary_max", "url",
               "posted", "expires", "verdict", "reasons", "status", "applied_at", "first_seen", "layers"]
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


def list_jobs(table) -> list[dict]:
    fields = LIST_FIELDS + ["employers"]  # "employers" only exists on the meta#mute item
    names = {f"#f{i}": f for i, f in enumerate(fields)}
    kwargs = {"ProjectionExpression": ", ".join(names), "ExpressionAttributeNames": names}
    jobs, employers = [], set()
    while True:
        page = table.scan(**kwargs)
        for it in page.get("Items", []):
            pk = it.get("pk", "")
            if pk == MUTE_PK:
                employers = {norm(e) for e in it.get("employers", [])}
            elif not pk.startswith("meta#"):
                jobs.append(shape(it))
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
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
        return response(200, {"jobs": list_jobs(table)})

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
