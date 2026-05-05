"""Ease-of-application scoring (0-100).

Measures: how hard is it to apply? Lower barrier = higher score.
"""
from __future__ import annotations

from datetime import date, datetime, timezone


def score_ease(grant: dict) -> tuple[float, dict]:
    """Returns (ease_score 0-100, details_dict)."""
    details: dict = {}

    # --- Deadline proximity ---
    deadline_score, days_left = _score_deadline(grant.get("close_date", ""))
    details["days_until_deadline"] = days_left
    details["deadline_score"] = deadline_score

    # --- Attachment count ---
    attach_count = grant.get("attachment_count")
    attach_score = _score_attachments(attach_count)
    details["attachment_count"] = attach_count
    details["attachment_score"] = attach_score

    # --- Application complexity hints from description ---
    complexity_score, complexity_note = _score_complexity(
        grant.get("description", ""),
        grant.get("eligibility_raw", ""),
    )
    details["complexity_note"] = complexity_note
    details["complexity_score"] = complexity_score

    # Weighted composite
    total = (
        deadline_score * 0.45
        + attach_score * 0.25
        + complexity_score * 0.30
    )
    total = max(0.0, min(100.0, total))
    return round(total, 2), details


def _score_deadline(close_date_str: str) -> tuple[float, int | None]:
    """Returns (score, days_left). None days_left means no deadline."""
    if not close_date_str:
        # Ongoing / no deadline = easy-ish
        return 80.0, None

    try:
        close = date.fromisoformat(close_date_str[:10])
    except ValueError:
        return 80.0, None

    today = datetime.now(timezone.utc).date()
    days_left = (close - today).days

    if days_left < 0:
        return 0.0, days_left
    if days_left < 14:
        score = 20.0
    elif days_left < 30:
        score = 40.0
    elif days_left < 60:
        score = 60.0
    elif days_left < 90:
        score = 80.0
    else:
        score = 100.0

    return score, days_left


def _score_attachments(count: int | None) -> float:
    if count is None:
        return 70.0  # unknown — neutral
    if count <= 3:
        return 100.0
    if count <= 6:
        return 70.0
    if count <= 10:
        return 50.0
    return 30.0


def _score_complexity(description: str, eligibility_raw: str) -> tuple[float, str]:
    """Heuristic complexity scoring from text."""
    text = f"{description} {eligibility_raw}".lower()

    score = 80.0  # Start optimistic
    notes = []

    # Penalty: requires prior federal grant experience
    if any(kw in text for kw in [
        "prior federal award", "previous federal award", "current recipient",
        "existing grantee", "prior award", "current award holders",
    ]):
        score -= 20
        notes.append("may require prior federal grant experience")

    # Penalty: extensive narrative required
    if any(kw in text for kw in [
        "letters of support", "project narrative", "technical approach",
        "management plan", "evaluation criteria", "merit review",
    ]):
        score -= 10
        notes.append("detailed narrative required")

    # Penalty: matching funds required
    if any(kw in text for kw in [
        "cost share", "cost-share", "matching funds", "non-federal match",
        "50% match", "25% match",
    ]):
        score -= 10
        notes.append("cost-share/matching funds required")

    # Bonus: standard SF-424 form
    if "sf-424" in text or "sf424" in text:
        score += 5
        notes.append("uses standard SF-424 form")

    # Bonus: SBIR Phase I (simpler than Phase II)
    if "phase i" in text and "sbir" in text:
        score += 10
        notes.append("SBIR Phase I (simpler)")

    score = max(20.0, min(100.0, score))
    return score, "; ".join(notes) if notes else "standard complexity"
