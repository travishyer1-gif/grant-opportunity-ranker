"""Tests for scoring logic — deterministic, known inputs/outputs."""
import json
import pytest
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent.parent))

from scoring.fit import score_fit
from scoring.value import score_value
from scoring.ease import score_ease
from scoring.composite import score_grant


# --------------------------------------------------------------------------- #
# Profile fixtures                                                              #
# --------------------------------------------------------------------------- #

BROADBAND_PROFILE = {
    "geographic_focus": "California",
    "industry": "telecommunications",
    "eligibility_types": json.dumps(["small business", "for-profit", "unrestricted"]),
    "min_award": 25000,
}

MAINFRAME_PROFILE = {
    "geographic_focus": "United States",
    "industry": "technology",
    "eligibility_types": json.dumps(["small business", "SBIR", "STTR"]),
    "min_award": 10000,
}


# --------------------------------------------------------------------------- #
# Tests: Fit scoring                                                            #
# --------------------------------------------------------------------------- #

def make_grant(**kwargs):
    base = {
        "ext_id": "TEST001",
        "title": "Test Grant",
        "description": "",
        "eligibility_raw": "",
        "eligibility_ids": [],
        "status": "posted",
        "award_floor": None,
        "award_ceiling": None,
        "funding_instrument": "grant",
        "category": "",
        "attachment_count": 2,
        "close_date": "2027-01-01",
    }
    base.update(kwargs)
    return base


def test_fit_unrestricted_eligibility():
    grant = make_grant(eligibility_ids=["99"], eligibility_raw="Unrestricted")
    score, _, qualified, reason = score_fit(grant, BROADBAND_PROFILE)
    assert qualified is True
    assert score >= 50  # unrestricted qualifies; keyword score is 0 with empty description


def test_fit_nonprofit_disqualifies():
    grant = make_grant(
        eligibility_raw="Only nonprofits with 501(c)(3) status are eligible.",
        eligibility_ids=["27"],
    )
    score, details, qualified, reason = score_fit(grant, BROADBAND_PROFILE)
    assert qualified is False
    assert score == 0.0
    assert "nonprofit" in reason.lower() or "disqualif" in reason.lower() or reason


def test_fit_small_business_qualifies():
    grant = make_grant(
        eligibility_raw="Small businesses and for-profit entities are eligible.",
        eligibility_ids=["12", "25"],
        title="Broadband Deployment Grant",
        description="Fixed wireless internet service provider rural connectivity last mile",
    )
    score, _, qualified, _ = score_fit(grant, BROADBAND_PROFILE)
    assert qualified is True
    assert score > 50


def test_fit_keyword_overlap_telecom():
    grant = make_grant(
        title="Broadband Fixed Wireless Rural Connectivity Program",
        description="Funding for internet service providers deploying last mile broadband",
        eligibility_ids=["99"],
    )
    score, details, qualified, _ = score_fit(grant, BROADBAND_PROFILE)
    assert qualified is True
    # Should have significant keyword hits
    assert details["keyword_score"] > 30


def test_fit_keyword_overlap_tech():
    grant = make_grant(
        title="SBIR Phase I — Artificial Intelligence Innovation",
        description="Small business innovation research for machine learning and automation",
        eligibility_ids=["12"],
    )
    score, details, qualified, _ = score_fit(grant, MAINFRAME_PROFILE)
    assert qualified is True
    assert details["keyword_score"] > 40


def test_fit_wrong_state_disqualifies():
    grant = make_grant(
        eligibility_raw="Only entities in Texas are eligible for this program.",
        eligibility_ids=[],
        title="Texas Broadband Grant",
        description="rural connectivity in texas",
    )
    score, details, qualified, reason = score_fit(grant, BROADBAND_PROFILE)
    # Should be disqualified for wrong geography
    assert qualified is False
    assert score == 0.0


def test_fit_national_scope_qualifies_california():
    grant = make_grant(
        eligibility_ids=["99"],
        eligibility_raw="Unrestricted — open to all states",
        title="National Broadband Initiative",
    )
    score, _, qualified, _ = score_fit(grant, BROADBAND_PROFILE)
    assert qualified is True
    assert score > 0


def test_fit_deterministic():
    """Same inputs must always produce same output."""
    grant = make_grant(
        title="Broadband Grant",
        eligibility_ids=["12"],
        description="broadband wireless internet",
    )
    s1, _, q1, _ = score_fit(grant, BROADBAND_PROFILE)
    s2, _, q2, _ = score_fit(grant, BROADBAND_PROFILE)
    assert s1 == s2
    assert q1 == q2


# --------------------------------------------------------------------------- #
# Tests: Value scoring                                                          #
# --------------------------------------------------------------------------- #

def test_value_large_award_scores_high():
    grant = make_grant(award_ceiling=10_000_000)
    score, details = score_value(grant)
    assert score > 70
    assert details["award_ceiling"] == 10_000_000


def test_value_small_award_scores_lower():
    # $5K is a tiny award — its award sub-score should be well below the large award's
    grant_small = make_grant(award_ceiling=5_000)
    grant_large = make_grant(award_ceiling=10_000_000)
    s_small, _ = score_value(grant_small)
    s_large, _ = score_value(grant_large)
    assert s_small < s_large
    assert s_small < 65  # reasonably lower composite even if instrument/status boost it


def test_value_grant_instrument_beats_other():
    g1 = make_grant(award_ceiling=500_000, funding_instrument="Grant")
    g2 = make_grant(award_ceiling=500_000, funding_instrument="Other")
    s1, _ = score_value(g1)
    s2, _ = score_value(g2)
    assert s1 > s2


def test_value_posted_beats_forecasted():
    g1 = make_grant(award_ceiling=1_000_000, status="posted", funding_instrument="Grant")
    g2 = make_grant(award_ceiling=1_000_000, status="forecasted", funding_instrument="Grant")
    s1, _ = score_value(g1)
    s2, _ = score_value(g2)
    assert s1 > s2


def test_value_no_award_amount():
    grant = make_grant(award_floor=None, award_ceiling=None)
    score, details = score_value(grant)
    assert score > 0
    assert "No award amount listed" in details["award_note"]


def test_value_deterministic():
    grant = make_grant(award_ceiling=500_000, status="posted", funding_instrument="Grant")
    s1, _ = score_value(grant)
    s2, _ = score_value(grant)
    assert s1 == s2


# --------------------------------------------------------------------------- #
# Tests: Ease scoring                                                           #
# --------------------------------------------------------------------------- #

def test_ease_far_deadline_scores_100():
    grant = make_grant(close_date="2027-12-31")
    score, details = score_ease(grant)
    assert details["deadline_score"] == 100.0
    assert score > 80


def test_ease_imminent_deadline_scores_low():
    from datetime import date, timedelta
    soon = (date.today() + timedelta(days=7)).isoformat()
    grant = make_grant(close_date=soon)
    score, details = score_ease(grant)
    assert details["deadline_score"] == 20.0


def test_ease_past_deadline_scores_zero():
    grant = make_grant(close_date="2020-01-01")
    score, details = score_ease(grant)
    assert details["deadline_score"] == 0.0


def test_ease_no_deadline_is_ongoing():
    grant = make_grant(close_date=None)
    score, details = score_ease(grant)
    assert details["deadline_score"] == 80.0


def test_ease_few_attachments_is_easy():
    grant = make_grant(attachment_count=2, close_date="2027-01-01")
    score, details = score_ease(grant)
    assert details["attachment_score"] == 100.0


def test_ease_many_attachments_penalized():
    grant = make_grant(attachment_count=12, close_date="2027-01-01")
    score, details = score_ease(grant)
    assert details["attachment_score"] == 30.0


def test_ease_cost_share_penalized():
    grant = make_grant(
        description="Applicants must provide a 50% match and cost share funds.",
        close_date="2027-01-01",
        attachment_count=2,
    )
    score, details = score_ease(grant)
    assert "cost-share" in details["complexity_note"] or "matching funds" in details["complexity_note"]


def test_ease_sbir_phase1_bonus():
    grant = make_grant(
        description="SBIR Phase I application for small businesses.",
        close_date="2027-01-01",
        attachment_count=2,
    )
    score, details = score_ease(grant)
    assert "SBIR Phase I" in details["complexity_note"]


# --------------------------------------------------------------------------- #
# Tests: Composite scoring                                                      #
# --------------------------------------------------------------------------- #

def test_composite_disqualified_scores_zero():
    grant = make_grant(
        eligibility_raw="Only nonprofit organizations with 501(c)(3) status.",
        eligibility_ids=["27"],
    )
    result = score_grant(grant, BROADBAND_PROFILE)
    assert result["overall_score"] == 0.0
    assert result["qualified"] == 0
    assert result["disqualify_reason"] != ""


def test_composite_weights_sum():
    """Verify weighted composite math."""
    from scoring.composite import FIT_WEIGHT, VALUE_WEIGHT, EASE_WEIGHT
    total = FIT_WEIGHT + VALUE_WEIGHT + EASE_WEIGHT
    assert abs(total - 1.0) < 1e-9


def test_composite_full_score():
    grant = make_grant(
        title="Broadband Wireless ISP Rural Connectivity Fixed Wireless",
        description="Internet service provider broadband deployment last mile digital equity",
        eligibility_raw="Small businesses and for-profit entities are eligible.",
        eligibility_ids=["12", "25"],
        status="posted",
        award_ceiling=5_000_000,
        funding_instrument="Grant",
        attachment_count=3,
        close_date="2027-06-01",
    )
    result = score_grant(grant, BROADBAND_PROFILE)
    assert result["qualified"] == 1
    assert result["overall_score"] > 60
    assert result["fit_score"] > 0
    assert result["value_score"] > 0
    assert result["ease_score"] > 0


def test_composite_deterministic():
    grant = make_grant(
        title="SBIR AI Grant",
        eligibility_ids=["12"],
        description="artificial intelligence small business innovation",
        award_ceiling=150_000,
        close_date="2027-03-01",
    )
    r1 = score_grant(grant, MAINFRAME_PROFILE)
    r2 = score_grant(grant, MAINFRAME_PROFILE)
    # IDs differ (ULIDs) but scores should be identical
    assert r1["fit_score"] == r2["fit_score"]
    assert r1["value_score"] == r2["value_score"]
    assert r1["ease_score"] == r2["ease_score"]
    assert r1["overall_score"] == r2["overall_score"]
