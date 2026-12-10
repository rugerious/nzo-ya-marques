"""Minimal client for the Adzuna job search API (UK).

Adzuna is an aggregator: thousands of boards and employer sites behind one
search. The API returns only a snippet of each description, never the full ad.
Free keys are rate limited (per minute, day, week and month), so the radar asks
Adzuna once a day, one page per search, with a pause between calls.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request

BASE = "https://api.adzuna.com/v1/api/jobs/gb/search/1"
PAGE_SIZE = 50
MILES_TO_KM = 1.609


class AdzunaClient:
    def __init__(self, app_id: str, app_key: str, timeout: int = 20):
        self._auth = {"app_id": app_id, "app_key": app_key}
        self._timeout = timeout

    def search(self, keywords: str, location: str | None, distance_miles: int, max_days_old: int = 7) -> list[dict]:
        params = dict(self._auth, what=keywords, results_per_page=PAGE_SIZE, sort_by="date",
                      max_days_old=max_days_old, **{"content-type": "application/json"})
        if location:
            params["where"] = location
            params["distance"] = round(distance_miles * MILES_TO_KM)
        req = urllib.request.Request(BASE + "?" + urllib.parse.urlencode(params),
                                     headers={"User-Agent": "nzo-job-radar/1.0"})
        with urllib.request.urlopen(req, timeout=self._timeout) as resp:
            return json.loads(resp.read().decode("utf-8")).get("results", [])
