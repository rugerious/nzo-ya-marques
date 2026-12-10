"""GET /api/me: who is signed in, read from the token API Gateway already verified.

API Gateway's JWT authorizer checks the Cognito ID token (signature, issuer,
audience, expiry) before this code runs. The handler only reads the claims.
"""

from __future__ import annotations

import json


def groups_from(claim) -> list[str]:
    """cognito:groups arrives as a list or as a string like "[owner eu-west-2_x_Google]".

    Cognito also adds one group per external provider (<pool>_Google); those are
    plumbing, not roles, so they are left out.
    """
    if isinstance(claim, list):
        names = claim
    else:
        names = str(claim or "").strip("[]").replace(",", " ").split()
    return sorted(n for n in names if n and not n.endswith("_Google"))


def response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body),
    }


def handler(event, context):
    claims = (event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims")) or {}
    if not claims.get("sub"):
        return response(401, {"message": "Unauthorized"})  # belt and braces: the authorizer runs first
    return response(200, {
        "name": claims.get("name") or claims.get("email", ""),
        "email": claims.get("email", ""),
        "groups": groups_from(claims.get("cognito:groups")),
    })
