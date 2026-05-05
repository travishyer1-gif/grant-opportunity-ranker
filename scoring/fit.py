"""Fit / qualification scoring (0-100).

Measures: do we actually qualify for this grant?

Rules:
- Eligibility type mismatch  → qualified=False, score=0
- Geographic mismatch        → qualified=False, score=0
- Otherwise score 0-100 based on keyword + eligibility overlap
"""
from __future__ import annotations

import json
import re


# Eligibility IDs that are clearly open to for-profit / small business
_OPEN_IDS = {
    "99",   # Unrestricted
    "12",   # Small Businesses
    "25",   # For-profit organizations other than small businesses
}

# Text signals in eligibility that indicate disqualification for a for-profit
_DISQUALIFY_PATTERNS = [
    r"nonprofit",
    r"non-profit",
    r"501\(c\)",
    r"state governments? only",
    r"local governments? only",
    r"tribal governments?",
    r"institutions? of higher education",
    r"colleges? and universities",
]

# Keyword weights: how relevant is each token (checked against title+description)
_TELECOM_KEYWORDS = {
    "broadband": 10, "wisp": 12, "wireless internet": 10,
    "rural connectivity": 9, "telecommunications": 8, "fixed wireless": 10,
    "internet service": 8, "digital equity": 7, "last mile": 9,
    "broadband deployment": 10, "isp": 8, "fiber": 5, "spectrum": 6,
    "connectivity": 5, "network infrastructure": 6,
}
_TECH_KEYWORDS = {
    "artificial intelligence": 10, "sbir": 12, "sttr": 12,
    "automation": 8, "machine learning": 9, "technology development": 7,
    "software": 6, "innovation": 5, "ai": 7, "data": 4,
    "small business innovation": 10,
}


def score_fit(grant: dict, profile: dict) -> tuple[float, dict, bool, str]:
    """
    Returns (fit_score, details, qualified, disqualify_reason).
    fit_score: 0-100
    qualified: False means definitively excluded
    """
    details: dict = {}
    text = _combined_text(grant)
    profile_geo = (profile.get("geographic_focus") or "").lower()
    profile_industry = (profile.get("industry") or "").lower()
    profile_eligibility = [e.lower() for e in json.loads(profile.get("eligibility_types") or "[]")]
    eligibility_raw = (grant.get("eligibility_raw") or "").lower()
    eligibility_ids = set(grant.get("eligibility_ids") or [])

    # --- 1. Geographic qualification ---
    geo_score, geo_ok, geo_reason = _check_geography(text, eligibility_raw, profile_geo)
    if not geo_ok:
        return 0.0, {"geo": geo_reason}, False, geo_reason

    # --- 2. Eligibility type qualification ---
    elig_score, elig_ok, elig_reason = _check_eligibility(
        eligibility_raw, eligibility_ids, profile_eligibility
    )
    if not elig_ok:
        return 0.0, {"eligibility": elig_reason}, False, elig_reason

    # --- 3. Keyword / industry alignment ---
    kw_score, kw_details = _check_keywords(text, profile_industry)

    # Weighted composite
    total = (geo_score * 0.25) + (elig_score * 0.35) + (kw_score * 0.40)
    total = max(0.0, min(100.0, total))

    details = {
        "geo_score": round(geo_score, 1),
        "eligibility_score": round(elig_score, 1),
        "keyword_score": round(kw_score, 1),
        "keyword_hits": kw_details,
    }
    return round(total, 2), details, True, ""


def _check_geography(text: str, elig_raw: str, profile_geo: str) -> tuple[float, bool, str]:
    """Returns (score, is_qualified, reason)."""
    combined = f"{text} {elig_raw}"

    if profile_geo in ("united states", "national", "us", ""):
        return 100.0, True, ""

    # State-specific grants that target OTHER states are disqualifying
    state_pattern = re.compile(
        r"\b(alaska|alabama|arizona|arkansas|colorado|connecticut|delaware|florida|"
        r"georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|"
        r"maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|"
        r"nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|"
        r"north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
        r"south dakota|tennessee|texas|utah|vermont|virginia|washington|"
        r"west virginia|wisconsin|wyoming)\b",
        re.IGNORECASE,
    )
    states_mentioned = set(m.group(0).lower() for m in state_pattern.finditer(combined))

    # If our profile is California:
    if "california" in profile_geo:
        if not states_mentioned:
            # National grant — qualifies
            return 90.0, True, ""
        if "california" in states_mentioned:
            # Mentions CA specifically — great
            return 100.0, True, ""
        # Only mentions other states, not CA — likely disqualifying
        if len(states_mentioned) == 1:
            only_state = list(states_mentioned)[0]
            reason = f"Grant appears limited to {only_state.title()}, not California"
            return 0.0, False, reason
        # Multiple states mentioned including no CA — penalize but don't disqualify
        return 60.0, True, ""

    # Default: national scope is fine
    if not states_mentioned:
        return 85.0, True, ""
    if profile_geo.lower() in states_mentioned:
        return 100.0, True, ""
    return 70.0, True, ""


def _check_eligibility(
    elig_raw: str, elig_ids: set, profile_types: list[str]
) -> tuple[float, bool, str]:
    """Returns (score, is_qualified, reason)."""

    # Unrestricted = any entity type
    if "99" in elig_ids or "unrestricted" in elig_raw:
        return 100.0, True, ""

    # Explicit for-profit / small business IDs
    if elig_ids & _OPEN_IDS:
        return 90.0, True, ""

    # Disqualifying text patterns
    if elig_raw:
        for pat in _DISQUALIFY_PATTERNS:
            if re.search(pat, elig_raw, re.IGNORECASE):
                # But if "unrestricted" or "small business" is also mentioned, it may be multi-type
                if ("unrestricted" in elig_raw or "small business" in elig_raw
                        or "for-profit" in elig_raw):
                    return 70.0, True, ""
                reason = f"Eligibility may exclude for-profit: '{re.search(pat, elig_raw).group(0)}'"
                return 0.0, False, reason

    # Check if "small business" in profile and in text
    if "small business" in profile_types:
        if "small business" in elig_raw:
            return 90.0, True, ""

    # Unknown eligibility — cautiously qualified but low score
    if not elig_raw and not elig_ids:
        return 60.0, True, ""

    return 65.0, True, ""


def _check_keywords(text: str, industry: str) -> tuple[float, dict]:
    """Score keyword overlap. Returns (0-100, {keyword: hit_score})."""
    keyword_map = _TELECOM_KEYWORDS if industry == "telecommunications" else _TECH_KEYWORDS
    hits = {}
    total_weight = sum(keyword_map.values())
    earned = 0

    text_lower = text.lower()
    for kw, weight in keyword_map.items():
        if kw in text_lower:
            hits[kw] = weight
            earned += weight

    if total_weight == 0:
        return 0.0, hits

    raw_score = (earned / total_weight) * 100
    # Cap at 100, but any hit is worth at least 20
    if hits:
        raw_score = max(raw_score, 20.0)
    return min(100.0, round(raw_score, 1)), hits


def _combined_text(grant: dict) -> str:
    parts = [
        grant.get("title", ""),
        grant.get("description", ""),
        grant.get("eligibility_raw", ""),
        grant.get("category", ""),
    ]
    return " ".join(p for p in parts if p).lower()
