"""Job radar sieve: classifies a job posting before any scoring happens.

Three outcomes:
  EXCLUDE - the posting explicitly requires vetting the reader has ruled out
            (security clearance, nationality, multi-year history checks).
  CHECK   - the posting mentions checks vaguely; a human decides.
  KEEP    - no blocking signal found.

Rules are deterministic on purpose: cheap, explainable, testable.
Every decision carries the reasons and the exact text that triggered it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class Verdict(str, Enum):
    EXCLUDE = "exclude"
    CHECK = "check"
    KEEP = "keep"


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern
    verdict: Verdict


@dataclass
class Result:
    verdict: Verdict
    reasons: list[str] = field(default_factory=list)


I = re.IGNORECASE

# Hard blockers. Acronyms are matched case-sensitively and as whole words,
# so "SCCM", "SCADA" or "describe" never trigger the SC rule.
EXCLUDE_RULES = [
    Rule("security clearance", re.compile(r"\bsecurity[\s-]+clearance\b", I), Verdict.EXCLUDE),
    Rule("SC clearance", re.compile(r"\bSC\b"), Verdict.EXCLUDE),
    Rule("DV clearance", re.compile(r"\bDV\b[\s-]*(?:clear(?:ed|ance)?|vetting)", I), Verdict.EXCLUDE),
    Rule("developed vetting", re.compile(r"\bdeveloped\s+vetting\b", I), Verdict.EXCLUDE),
    Rule("BPSS", re.compile(r"\bBPSS\b", I), Verdict.EXCLUDE),
    Rule("NPPV", re.compile(r"\bNPPV\s*\d?\b", I), Verdict.EXCLUDE),
    Rule("UK nationality", re.compile(r"\b(?:UK|British)\s+(?:nationals?|nationality|citizens?|citizenship)\b", I), Verdict.EXCLUDE),
    Rule(
        "multi-year history check",
        re.compile(
            r"\b(?:3|5|three|five)[\s-]+years?'?\s+(?:of\s+)?(?:continuous\s+|unbroken\s+)?"
            r"(?:UK\s+)?(?:residen(?:ce|cy)|employment\s+history|address\s+history|history|checkable\s+history)",
            I,
        ),
        Verdict.EXCLUDE,
    ),
]

# Vague signals: not a blocker on their own, but worth a human look.
CHECK_RULES = [
    Rule("background checks", re.compile(r"\bbackground\s+(?:and\s+\w+\s+)?checks?\b", I), Verdict.CHECK),
    Rule("vetting", re.compile(r"\bvetting\b", I), Verdict.CHECK),
    Rule("screening", re.compile(r"\b(?:pre-?employment\s+)?screening\b", I), Verdict.CHECK),
]

# A blocker phrase near one of these is a statement that the check is NOT needed.
NEGATION = re.compile(
    r"\b(?:no|not\s+(?:required|needed|necessary)|without|isn'?t\s+required|does\s+not\s+require)\b", I
)
NEGATION_WINDOW = 30  # characters either side of the match


def _negated(text: str, start: int, end: int) -> bool:
    window = text[max(0, start - NEGATION_WINDOW): end + NEGATION_WINDOW]
    return bool(NEGATION.search(window))


def _snippet(text: str, start: int, end: int, pad: int = 40) -> str:
    s = text[max(0, start - pad): end + pad]
    return " ".join(s.split())


def _hits(text: str, rules: list[Rule]) -> list[str]:
    reasons = []
    for rule in rules:
        for m in rule.pattern.finditer(text):
            if _negated(text, m.start(), m.end()):
                continue
            reasons.append(f'{rule.name}: "…{_snippet(text, m.start(), m.end())}…"')
            break  # one reason per rule is enough
    return reasons


def classify(text: str) -> Result:
    """Classify a job posting's full text."""
    excluded = _hits(text, EXCLUDE_RULES)
    if excluded:
        return Result(Verdict.EXCLUDE, excluded)
    to_check = _hits(text, CHECK_RULES)
    if to_check:
        return Result(Verdict.CHECK, to_check)
    return Result(Verdict.KEEP, ["no blocking signal found"])
