"""Cognito pre sign-up trigger: only allow-listed Google accounts get in.

The allow-list is an SSM String parameter (comma-separated emails), created by
hand so that no email address ever lands in this public repo.
Raising an exception makes Cognito refuse the sign-up.
"""

from __future__ import annotations

import os

_cache: dict[str, set[str]] = {}


def allowed_emails(ssm=None) -> set[str]:
    if "emails" not in _cache:
        if ssm is None:
            import boto3
            ssm = boto3.client("ssm")
        raw = ssm.get_parameter(Name=os.environ["ALLOWLIST_PARAM"])["Parameter"]["Value"]
        _cache["emails"] = {e.strip().lower() for e in raw.split(",") if e.strip()}
    return _cache["emails"]


def decide(event: dict, allowed: set[str]) -> dict:
    """Return the event (accept) or raise (refuse)."""
    if event.get("triggerSource") != "PreSignUp_ExternalProvider":
        raise Exception("Sign-up is only possible with Google.")
    email = (event.get("request", {}).get("userAttributes", {}).get("email") or "").strip().lower()
    if not email or email not in allowed:
        raise Exception("This account is not invited.")
    return event


def handler(event, context):
    return decide(event, allowed_emails())
