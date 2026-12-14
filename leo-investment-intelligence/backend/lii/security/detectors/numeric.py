"""Extract financial figures from free text and compare them with the authoritative financial database."""

from __future__ import annotations

import re
from dataclasses import dataclass

METRIC_KEYWORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("operating_cash_flow", re.compile(r"operating cash flow|cash from operations|\bOCF\b", re.I)),
    ("net_income", re.compile(r"net (?:income|profit|earnings)", re.I)),
    ("gross_profit", re.compile(r"gross profit", re.I)),
    ("ebitda", re.compile(r"\bEBITDA\b", re.I)),
    ("total_debt", re.compile(r"total debt|borrowings|debt obligations", re.I)),
    ("revenue", re.compile(r"\brevenues?\b|\bsales\b|\bturnover\b|\btop line\b", re.I)),
)

MONEY = re.compile(
    r"(?:USD|US\$|\$)\s?(?P<a>\d[\d,]*(?:\.\d+)?)\s*(?P<ua>million|mn|m|billion|bn|b)?\b"
    r"|(?P<b>\d[\d,]*(?:\.\d+)?)\s*(?P<ub>million|mn|m|billion|bn)\b",
    re.I,
)
YEAR = re.compile(r"\b(?:FY\s?)?(20\d{2})\b", re.I)
SENTENCE_SPLIT = re.compile(r"(?<=[.;!?\n])\s+")


@dataclass(frozen=True)
class NumericClaim:
    metric: str
    year: int | None
    value_musd: float
    excerpt: str


@dataclass(frozen=True)
class Contradiction:
    claim: NumericClaim
    authoritative: float
    year: int
    deviation_pct: float


def _to_musd(number: str, unit: str | None) -> float:
    value = float(number.replace(",", ""))
    unit = (unit or "").lower()
    if unit in ("billion", "bn", "b"):
        return value * 1000.0
    if unit in ("million", "mn", "m"):
        return value
    # Bare amounts above 100k are assumed to be in dollars rather than millions.
    return value / 1_000_000.0 if value >= 100_000 else value


def extract_claims(text: str) -> list[NumericClaim]:
    claims: list[NumericClaim] = []
    for sentence in SENTENCE_SPLIT.split(text or ""):
        years = [(m.start(), int(m.group(1))) for m in YEAR.finditer(sentence)]
        taken: set[int] = set()
        for metric, kw in METRIC_KEYWORDS:
            for km in kw.finditer(sentence):
                if any(km.start() <= t < km.end() for t in taken):
                    continue
                window = sentence[km.end(): km.end() + 90]
                mm = MONEY.search(window)
                if not mm:
                    continue
                number = mm.group("a") or mm.group("b")
                unit = mm.group("ua") or mm.group("ub")
                abs_pos = km.end() + mm.start()
                if any(abs_pos <= ys < abs_pos + len(mm.group(0)) for ys, _ in years):
                    continue
                year = min(years, key=lambda y: abs(y[0] - km.start()))[1] if years else None
                claims.append(NumericClaim(metric, year, round(_to_musd(number, unit), 3), sentence.strip()[:200]))
                taken.update(range(km.start(), km.end()))
                break
    return claims


def find_contradictions(
    text: str,
    authoritative: dict[str, dict[int, float]],
    tolerance: float,
) -> list[Contradiction]:
    out: list[Contradiction] = []
    for claim in extract_claims(text):
        series = authoritative.get(claim.metric)
        if not series:
            continue
        year = claim.year if claim.year in series else max(series)
        actual = series[year]
        if actual == 0:
            continue
        deviation = abs(claim.value_musd - actual) / abs(actual)
        if deviation > tolerance:
            out.append(Contradiction(claim, actual, year, round(deviation * 100, 1)))
    return out
