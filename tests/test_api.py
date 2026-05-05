"""Tests for the grants.gov API client and response parsing."""
import json
import pytest
from unittest.mock import MagicMock, patch

import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent.parent))

from api.grants_gov import GrantsGovClient, _parse_date, _strip_html


# --------------------------------------------------------------------------- #
# Fixtures                                                                      #
# --------------------------------------------------------------------------- #

SEARCH_RESPONSE = {
    "hitCount": 2,
    "startRecord": 0,
    "oppHits": [
        {
            "id": "123456",
            "number": "USDA-RD-2026-001",
            "title": "ReConnect Broadband Program Round 5",
            "agencyCode": "USDA-RD",
            "agency": "USDA Rural Development",
            "openDate": "01/15/2026",
            "closeDate": "05/15/2026",
            "oppStatus": "posted",
            "docType": "synopsis",
            "cfdaList": ["10.886"],
        },
        {
            "id": "789012",
            "number": "NTIA-2026-BEAD",
            "title": "BEAD Program — Last Mile Connectivity",
            "agencyCode": "DOC-NTIA",
            "agency": "NTIA",
            "openDate": "02/01/2026",
            "closeDate": "06/30/2026",
            "oppStatus": "forecasted",
            "docType": "synopsis",
            "cfdaList": ["11.557"],
        },
    ],
}

DETAIL_RESPONSE = {
    "id": 123456,
    "opportunityNumber": "USDA-RD-2026-001",
    "opportunityTitle": "ReConnect Broadband Program Round 5",
    "synopsis": {
        "agencyCode": "USDA-RD",
        "agencyName": "USDA Rural Development",
        "synopsisDesc": "<p>Broadband rural connectivity grants for ISPs.</p>",
        "postingDateStr": "2026-01-15-00-00-00",
        "responseDateStr": "2026-05-15-00-00-00",
        "awardFloor": "25000",
        "awardCeiling": "25000000",
        "estimatedFunding": "500000000",
        "applicantEligibilityDesc": "Small businesses and for-profit entities are eligible.",
        "applicantTypes": [
            {"id": "12", "description": "Small Businesses"},
            {"id": "25", "description": "For-profit organizations"},
        ],
        "fundingInstruments": [
            {"id": "G", "description": "Grant"},
        ],
        "fundingActivityCategories": [
            {"id": "AR", "description": "Agriculture"},
        ],
    },
    "topAgencyDetails": {
        "agencyName": "US Department of Agriculture",
        "agencyCode": "USDA",
    },
    "synopsisAttachmentFolders": [
        {"id": 1, "folderName": "NOFO", "folderType": "Full Announcement"},
        {"id": 2, "folderName": "Forms", "folderType": "Other Supporting Documents"},
    ],
    "cfdaInformation": [{"number": "10.886"}],
}


# --------------------------------------------------------------------------- #
# Tests: search parsing                                                         #
# --------------------------------------------------------------------------- #

def test_parse_hit_basic():
    hit = SEARCH_RESPONSE["oppHits"][0]
    parsed = GrantsGovClient.parse_hit(hit)
    assert parsed["ext_id"] == "123456"
    assert parsed["title"] == "ReConnect Broadband Program Round 5"
    assert parsed["agency_code"] == "USDA-RD"
    assert parsed["status"] == "posted"
    assert parsed["open_date"] == "2026-01-15"
    assert parsed["close_date"] == "2026-05-15"
    assert parsed["cfda_codes"] == ["10.886"]
    assert "grants.gov" in parsed["url"]


def test_parse_hit_forecasted():
    hit = SEARCH_RESPONSE["oppHits"][1]
    parsed = GrantsGovClient.parse_hit(hit)
    assert parsed["status"] == "forecasted"
    assert parsed["ext_id"] == "789012"


def test_parse_detail_basic():
    parsed = GrantsGovClient.parse_detail(DETAIL_RESPONSE)
    assert parsed["ext_id"] == "123456"
    assert parsed["title"] == "ReConnect Broadband Program Round 5"
    assert parsed["award_floor"] == 25000
    assert parsed["award_ceiling"] == 25000000
    assert parsed["attachment_count"] == 2
    assert "Grant" in parsed["funding_instrument"]
    assert "Small Businesses" in parsed["eligibility_raw"]
    assert "12" in parsed["eligibility_ids"]


def test_parse_detail_description_stripped():
    parsed = GrantsGovClient.parse_detail(DETAIL_RESPONSE)
    # HTML should be stripped
    assert "<p>" not in parsed["description"]
    assert "Broadband rural connectivity" in parsed["description"]


# --------------------------------------------------------------------------- #
# Tests: date parsing                                                           #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("raw,expected", [
    ("01/15/2026", "2026-01-15"),
    ("12/31/2025", "2025-12-31"),
    ("2026-05-15", "2026-05-15"),
    ("2026-05-15-00-00-00", "2026-05-15"),
    ("", ""),
    (None, ""),
])
def test_parse_date(raw, expected):
    assert _parse_date(raw or "") == expected


# --------------------------------------------------------------------------- #
# Tests: HTML stripping                                                         #
# --------------------------------------------------------------------------- #

def test_strip_html():
    html = "<p>Hello <b>world</b>. <br/> New line.</p>"
    assert "<" not in _strip_html(html)
    assert "Hello" in _strip_html(html)
    assert "world" in _strip_html(html)


def test_strip_html_empty():
    assert _strip_html("") == ""
    assert _strip_html(None) == ""


# --------------------------------------------------------------------------- #
# Tests: API client with mocked requests                                        #
# --------------------------------------------------------------------------- #

def test_search_sends_correct_payload():
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"hitCount": 0, "oppHits": []}
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        client = GrantsGovClient()
        client.search("broadband", rows=10)

        call_args = mock_post.call_args
        payload = call_args[1]["json"]
        assert payload["keyword"] == "broadband"
        assert payload["rows"] == 10
        assert "forecasted" in payload["oppStatuses"]


def test_search_all_paginates():
    """search_all should stop when batch is empty."""
    with patch.object(GrantsGovClient, "search") as mock_search:
        # First call returns 2 hits, second call returns 0
        mock_search.side_effect = [
            {"hitCount": 5, "oppHits": [{"id": "1"}, {"id": "2"}]},
            {"hitCount": 5, "oppHits": []},
        ]
        client = GrantsGovClient(rate_limit_delay=0)
        hits = client.search_all("broadband", max_results=5)
        assert len(hits) == 2


def test_detail_uses_form_post():
    with patch("requests.Session.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.json.return_value = DETAIL_RESPONSE
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        client = GrantsGovClient()
        result = client.detail("123456")

        call_args = mock_post.call_args
        assert call_args[1]["data"] == {"oppId": "123456"}
        assert "application/x-www-form-urlencoded" in call_args[1]["headers"]["Content-Type"]
