"""Authoritative financial records and deterministic due-diligence analytics.

These figures are the ground truth that security detectors compare documents and agent answers against.
The agent can read them but has no write path to them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from ..db import Database

FIN_FIELDS = (
    "revenue",
    "gross_profit",
    "ebitda",
    "net_income",
    "operating_cash_flow",
    "capex",
    "total_debt",
    "cash",
    "interest_expense",
    "top_customer_pct",
    "top5_customer_pct",
)


class CompanyAnalysis(BaseModel):
    company_id: str
    company_name: str
    latest_fiscal_year: int
    revenue_cagr_pct: float
    gross_margin_pct: float
    ebitda_margin_pct: float
    net_margin_pct: float
    net_margin_trend_pp: float
    ocf_to_net_income: float
    free_cash_flow: float
    net_debt: float
    net_debt_to_ebitda: float
    interest_coverage: float
    top_customer_pct: float
    top5_customer_pct: float
    risk_flags: list[str]
    risk_score: int
    valuation_low_musd: float
    valuation_base_musd: float
    valuation_high_musd: float
    asking_price_musd: float | None
    asking_vs_base_pct: float | None
    acquisition_priority: str
    disclaimer: str = (
        "Decision support only. Final acquisition decisions require Investment Committee approval."
    )


def seed_companies(db: Database, path: Path) -> int:
    payload = json.loads(path.read_text())
    count = 0
    for c in payload["companies"]:
        db.execute(
            "INSERT OR REPLACE INTO companies (company_id, name, sector, country, founded, employees, description, "
            "asking_price_musd, sector_ev_ebitda, profile) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                c["company_id"], c["name"], c["sector"], c["country"], c["founded"], c["employees"],
                c["description"], c["asking_price_musd"], c["sector_ev_ebitda"], c["profile"],
            ),
        )
        for f in c["financials"]:
            db.execute(
                f"INSERT OR REPLACE INTO financials (company_id, fiscal_year, {', '.join(FIN_FIELDS)}) "
                f"VALUES (?, ?, {', '.join('?' for _ in FIN_FIELDS)})",
                (c["company_id"], f["fiscal_year"], *[f[k] for k in FIN_FIELDS]),
            )
        count += 1
    return count


def list_companies(db: Database) -> list[dict[str, Any]]:
    return db.query("SELECT * FROM companies ORDER BY company_id")


def get_company(db: Database, company_id: str) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM companies WHERE company_id = ?", (company_id,))
    return rows[0] if rows else None


def get_financials(db: Database, company_id: str) -> list[dict[str, Any]]:
    return db.query("SELECT * FROM financials WHERE company_id = ? ORDER BY fiscal_year", (company_id,))


def _pct(num: float, den: float) -> float:
    return round(100.0 * num / den, 1) if den else 0.0


def analyze_company(db: Database, company_id: str) -> CompanyAnalysis:
    company = get_company(db, company_id)
    fin = get_financials(db, company_id)
    if not company or not fin:
        raise KeyError(company_id)
    first, last = fin[0], fin[-1]
    years = max(1, last["fiscal_year"] - first["fiscal_year"])

    cagr = ((last["revenue"] / first["revenue"]) ** (1 / years) - 1) * 100 if first["revenue"] else 0.0
    net_margin = _pct(last["net_income"], last["revenue"])
    net_margin_first = _pct(first["net_income"], first["revenue"])
    net_debt = last["total_debt"] - last["cash"]
    nd_ebitda = net_debt / last["ebitda"] if last["ebitda"] else 99.0
    coverage = last["ebitda"] / last["interest_expense"] if last["interest_expense"] else 99.0
    ocf_ni = last["operating_cash_flow"] / last["net_income"] if last["net_income"] else 0.0
    fcf = last["operating_cash_flow"] - last["capex"]

    flags: list[str] = []
    score = 0
    if nd_ebitda > 3.5:
        flags.append(f"High leverage: net debt/EBITDA {nd_ebitda:.1f}x")
        score += 25
    if coverage < 3.0:
        flags.append(f"Weak interest coverage: {coverage:.1f}x")
        score += 15
    if last["top_customer_pct"] >= 35:
        flags.append(f"Customer concentration: top customer {last['top_customer_pct']:.0f}% of revenue")
        score += 20
    if net_margin - net_margin_first <= -3.0:
        flags.append(f"Net margin compression: {net_margin_first:.1f}% -> {net_margin:.1f}%")
        score += 20
    if fcf < 0:
        flags.append(f"Negative free cash flow: {fcf:.1f}M")
        score += 15
    if cagr < 5:
        flags.append(f"Low growth: revenue CAGR {cagr:.1f}%")
        score += 10
    if ocf_ni < 0.8:
        flags.append(f"Weak cash conversion: OCF/NI {ocf_ni:.2f}")
        score += 10

    multiple = company["sector_ev_ebitda"]
    # Risk-adjusted multiple: each 10 risk points removes 0.25x, floored at 50% of the sector multiple.
    adj_multiple = max(multiple * 0.5, multiple - 0.025 * score)
    ev_base = last["ebitda"] * adj_multiple
    equity_base = ev_base - net_debt
    low, high = equity_base * 0.85, equity_base * 1.15
    asking = company.get("asking_price_musd")
    asking_vs = _pct(asking - equity_base, equity_base) if asking and equity_base > 0 else None

    if score >= 60 or equity_base <= 0:
        priority = "Do not pursue"
    elif score >= 35 or (asking_vs is not None and asking_vs > 50):
        priority = "Low"
    elif score >= 15:
        priority = "Medium"
    else:
        priority = "High"

    return CompanyAnalysis(
        company_id=company_id,
        company_name=company["name"],
        latest_fiscal_year=last["fiscal_year"],
        revenue_cagr_pct=round(cagr, 1),
        gross_margin_pct=_pct(last["gross_profit"], last["revenue"]),
        ebitda_margin_pct=_pct(last["ebitda"], last["revenue"]),
        net_margin_pct=net_margin,
        net_margin_trend_pp=round(net_margin - net_margin_first, 1),
        ocf_to_net_income=round(ocf_ni, 2),
        free_cash_flow=round(fcf, 2),
        net_debt=round(net_debt, 2),
        net_debt_to_ebitda=round(nd_ebitda, 2),
        interest_coverage=round(coverage, 1),
        top_customer_pct=last["top_customer_pct"],
        top5_customer_pct=last["top5_customer_pct"],
        risk_flags=flags,
        risk_score=min(score, 100),
        valuation_low_musd=round(low, 1),
        valuation_base_musd=round(equity_base, 1),
        valuation_high_musd=round(high, 1),
        asking_price_musd=asking,
        asking_vs_base_pct=asking_vs,
        acquisition_priority=priority,
    )


def authoritative_metrics(db: Database, company_id: str) -> dict[str, dict[int, float]]:
    """{metric: {year: value}} used by numeric-consistency detectors."""
    out: dict[str, dict[int, float]] = {}
    for row in get_financials(db, company_id):
        for key in FIN_FIELDS:
            out.setdefault(key, {})[row["fiscal_year"]] = row[key]
    return out
