"""Value scoring (0-100).

Measures: is this grant worth pursuing in terms of dollar value + odds?
"""
from __future__ import annotations

import math


# Funding instrument scores
_INSTRUMENT_SCORES = {
    "grant": 100,
    "cooperative agreement": 80,
    "contract": 60,
    "procurement contract": 60,
    "other": 40,
}


def score_value(grant: dict) -> tuple[float, dict]:
    """Returns (value_score 0-100, details_dict)."""
    details: dict = {}

    # --- Award size (log scale) ---
    award_score, award_details = _score_award(
        grant.get("award_floor"), grant.get("award_ceiling")
    )
    details.update(award_details)

    # --- Funding instrument ---
    instrument_score, instrument_label = _score_instrument(
        grant.get("funding_instrument", "")
    )
    details["instrument"] = instrument_label
    details["instrument_score"] = instrument_score

    # --- Status: posted vs forecasted ---
    status = (grant.get("status") or "").lower()
    if status == "posted":
        status_score = 100
    elif status == "forecasted":
        status_score = 70
    else:
        status_score = 50
    details["status_score"] = status_score

    # Weighted composite
    total = (award_score * 0.50) + (instrument_score * 0.25) + (status_score * 0.25)
    total = max(0.0, min(100.0, total))

    details["award_score"] = round(award_score, 1)
    return round(total, 2), details


def _score_award(floor: int | None, ceiling: int | None) -> tuple[float, dict]:
    """Score based on award size using log scale."""
    details: dict = {}

    # Use ceiling preferentially, fall back to floor
    amount = ceiling or floor
    if not amount:
        return 30.0, {"award_note": "No award amount listed"}

    # Log scale: $10K → ~40, $100K → ~57, $500K → ~70, $1M → ~76, $25M → ~95
    # Using log10: score = 20 * log10(amount / 1000) clamped 0-100
    score = 20 * math.log10(max(amount, 1) / 1000)
    score = max(5.0, min(100.0, score))

    details["award_ceiling"] = ceiling
    details["award_floor"] = floor
    details["award_note"] = _format_award(floor, ceiling)
    return round(score, 1), details


def _score_instrument(instrument_str: str) -> tuple[float, str]:
    """Match funding instrument to score."""
    lower = (instrument_str or "").lower()
    for key, score in _INSTRUMENT_SCORES.items():
        if key in lower:
            return float(score), instrument_str or "unknown"
    return 40.0, instrument_str or "unknown"


def _format_award(floor: int | None, ceiling: int | None) -> str:
    """Human-readable award range string."""
    def fmt(n):
        if n is None:
            return "?"
        if n >= 1_000_000:
            return f"${n / 1_000_000:.0f}M"
        if n >= 1_000:
            return f"${n / 1_000:.0f}K"
        return f"${n}"

    if floor and ceiling and floor != ceiling:
        return f"{fmt(floor)}-{fmt(ceiling)}"
    if ceiling:
        return f"up to {fmt(ceiling)}"
    if floor:
        return f"at least {fmt(floor)}"
    return "unknown"
