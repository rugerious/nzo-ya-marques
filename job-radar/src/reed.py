"""Minimal client for the reed.co.uk Jobseeker API.

Auth is HTTP Basic: the API key is the username, the password is empty.
No third-party dependencies, so the Lambda package stays tiny.
"""

from __future__ import annotations

import base64
import json
import urllib.parse
import urllib.request

BASE = "https://www.reed.co.uk/api/1.0"
PAGE_SIZE = 100  # Reed's maximum resultsToTake


class ReedClient:
    def __init__(self, api_key: str, timeout: int = 20):
        token = base64.b64encode(f"{api_key}:".encode()).decode()
        self._headers = {"Authorization": f"Basic {token}", "User-Agent": "nzo-job-radar/1.0"}
        self._timeout = timeout

    def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{BASE}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers=self._headers)
        with urllib.request.urlopen(req, timeout=self._timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def search(self, keywords: str, location: str | None, distance_miles: int, max_pages: int = 2) -> list[dict]:
        """All results for one keyword search, up to max_pages pages."""
        results: list[dict] = []
        for page in range(max_pages):
            params = {"keywords": keywords, "resultsToTake": PAGE_SIZE, "resultsToSkip": page * PAGE_SIZE}
            if location:
                params["locationName"] = location
                params["distanceFromLocation"] = distance_miles
            batch = self._get("/search", params).get("results", [])
            results.extend(batch)
            if len(batch) < PAGE_SIZE:
                break
        return results

    def details(self, job_id: int) -> dict:
        """Full posting, including the complete description."""
        return self._get(f"/jobs/{job_id}")
