"""Task 9: measure the sieve against your own reading of real postings.

1. Draw a sample (stdin is the output of `aws dynamodb scan ... --output json`):
     python3 job-radar/tools/sieve_check.py sample sieve-sample.csv < scan.json
   Keep, check and exclude are all represented, keep most of all, because a
   false "keep" is the expensive mistake: a job you apply to and cannot take.
2. Open each URL, read the ad, write keep / check / exclude in the "mine" column.
3. Score it:
     python3 job-radar/tools/sieve_check.py score sieve-sample.csv
"""

from __future__ import annotations

import csv
import json
import random
import sys
from collections import Counter

SAMPLE = {"keep": 60, "check": 20, "exclude": 20}
VERDICTS = ("keep", "check", "exclude")


def flatten(dynamo_item: dict) -> dict:
    out = {}
    for k, v in dynamo_item.items():
        (kind, val), = v.items()
        out[k] = [list(x.values())[0] for x in val] if kind == "L" else val
    return out


def sample(items: list[dict], sizes=SAMPLE, seed: int = 9) -> list[dict]:
    rnd = random.Random(seed)
    jobs = [i for i in items if not i.get("pk", "").startswith("meta#") and i.get("status") != "expired"]
    picked = []
    for verdict, n in sizes.items():
        pool = sorted((j for j in jobs if j.get("verdict") == verdict), key=lambda j: j["pk"])
        picked.extend(rnd.sample(pool, min(n, len(pool))))
    return picked


def score(rows: list[dict]) -> dict:
    judged = [r for r in rows if r.get("mine", "").strip().lower() in VERDICTS]
    pairs = Counter((r["verdict"], r["mine"].strip().lower()) for r in judged)
    agree = sum(n for (a, b), n in pairs.items() if a == b)
    return {
        "judged": len(judged),
        "agreement": round(agree / len(judged), 3) if judged else None,
        "false_keep": [r["url"] for r in judged if r["verdict"] == "keep" and r["mine"].strip().lower() == "exclude"],
        "false_exclude": [r["url"] for r in judged if r["verdict"] == "exclude" and r["mine"].strip().lower() == "keep"],
        "pairs": {f"{a}->{b}": n for (a, b), n in sorted(pairs.items())},
    }


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("sample", "score"):
        print(__doc__)
        return 2
    path = argv[2]
    if argv[1] == "sample":
        items = [flatten(i) for i in json.load(sys.stdin)["Items"]]
        rows = sample(items)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["pk", "verdict", "mine", "title", "employer", "url", "reason"])
            for j in rows:
                w.writerow([j["pk"], j["verdict"], "", j.get("title", ""), j.get("employer", ""), j.get("url", ""),
                            (j.get("reasons") or [""])[0]])
        print(f"{len(rows)} jobs written to {path}: fill the 'mine' column with keep, check or exclude")
    else:
        with open(path, encoding="utf-8-sig") as f:
            print(json.dumps(score(list(csv.DictReader(f))), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
