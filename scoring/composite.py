"""Composite scoring: weighted average of fit + value + ease."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ulid import ULID

from .fit import score_fit
from .value import score_value
from .ease import score_ease

# Weights must sum to 1.0
FIT_WEIGHT = 0.40
VALUE_WEIGHT = 0.30
EASE_WEIGHT = 0.30


def score_grant(grant: dict, profile: dict) -> dict:
    """
    Score a grant against a profile.

    Returns a dict matching the grant_scores table schema (minus the DB id).
    Scoring is fully deterministic — same inputs → same outputs.
    """
    fit_score, fit_details, qualified, disqualify_reason = score_fit(grant, profile)
    value_score, value_details = score_value(grant)
    ease_score, ease_details = score_ease(grant)

    if not qualified:
        overall_score = 0.0
    else:
        overall_score = (
            fit_score * FIT_WEIGHT
            + value_score * VALUE_WEIGHT
            + ease_score * EASE_WEIGHT
        )
        overall_score = round(max(0.0, min(100.0, overall_score)), 2)

    return {
        "id": str(ULID()),
        "grant_id": grant.get("ext_id", ""),
        "fit_score": round(fit_score, 2),
        "value_score": round(value_score, 2),
        "ease_score": round(ease_score, 2),
        "overall_score": overall_score,
        "fit_details": json.dumps(fit_details),
        "value_details": json.dumps(value_details),
        "ease_details": json.dumps(ease_details),
        "qualified": 1 if qualified else 0,
        "disqualify_reason": disqualify_reason,
        "scored_at": datetime.now(timezone.utc).isoformat(),
    }
