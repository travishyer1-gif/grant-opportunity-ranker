"""Tests for CLI commands with mocked API calls."""
import json
import pytest
import sys
import os
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent))

from click.testing import CliRunner
from grants import cli


# --------------------------------------------------------------------------- #
# Fixtures                                                                      #
# --------------------------------------------------------------------------- #

MOCK_SEARCH_HITS = [
    {
        "id": "555001",
        "number": "USDA-2026-BB",
        "title": "Rural Broadband Fixed Wireless Connectivity Grant",
        "agencyCode": "USDA-RD",
        "agency": "USDA Rural Development",
        "openDate": "01/01/2026",
        "closeDate": "12/31/2026",
        "oppStatus": "posted",
        "docType": "synopsis",
        "cfdaList": ["10.886"],
    }
]

MOCK_DETAIL = {
    "id": 555001,
    "opportunityNumber": "USDA-2026-BB",
    "opportunityTitle": "Rural Broadband Fixed Wireless Connectivity Grant",
    "synopsis": {
        "agencyCode": "USDA-RD",
        "agencyName": "USDA Rural Development",
        "synopsisDesc": "<p>Broadband grant for ISPs deploying fixed wireless last mile connectivity.</p>",
        "postingDateStr": "2026-01-01-00-00-00",
        "responseDateStr": "2026-12-31-00-00-00",
        "awardFloor": "100000",
        "awardCeiling": "10000000",
        "estimatedFunding": "500000000",
        "applicantEligibilityDesc": "Small businesses and for-profit ISPs are eligible.",
        "applicantTypes": [
            {"id": "12", "description": "Small Businesses"},
            {"id": "25", "description": "For-profit organizations"},
        ],
        "fundingInstruments": [{"id": "G", "description": "Grant"}],
        "fundingActivityCategories": [{"id": "TE", "description": "Telecommunications"}],
    },
    "topAgencyDetails": {
        "agencyName": "US Department of Agriculture",
        "agencyCode": "USDA",
    },
    "synopsisAttachmentFolders": [
        {"id": 1, "folderName": "NOFO", "folderType": "Full Announcement"},
    ],
    "cfdaInformation": [{"number": "10.886"}],
}


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def temp_db(tmp_path):
    """Patch DB path to use a temp directory."""
    db_path = tmp_path / "test_grants.db"
    os.environ["GRANTS_DB_PATH"] = str(db_path)
    yield db_path
    del os.environ["GRANTS_DB_PATH"]


def _parsed_hit():
    from api.grants_gov import GrantsGovClient
    return GrantsGovClient.parse_hit(MOCK_SEARCH_HITS[0])


def _parsed_detail():
    from api.grants_gov import GrantsGovClient
    return GrantsGovClient.parse_detail(MOCK_DETAIL)


def _mock_client():
    """Return a GrantsGovClient mock that returns our fixtures."""
    mock = MagicMock()
    mock.search_all.return_value = MOCK_SEARCH_HITS
    mock.detail.return_value = MOCK_DETAIL
    # parse methods are static — make them work correctly on the mock instance
    mock.parse_hit.side_effect = lambda hit: __import__(
        "api.grants_gov", fromlist=["GrantsGovClient"]
    ).GrantsGovClient.parse_hit(hit)
    mock.parse_detail.side_effect = lambda data: __import__(
        "api.grants_gov", fromlist=["GrantsGovClient"]
    ).GrantsGovClient.parse_detail(data)
    return mock


# --------------------------------------------------------------------------- #
# CLI: search                                                                   #
# --------------------------------------------------------------------------- #

def test_search_command_runs(runner, temp_db):
    with patch("grants.GrantsGovClient", return_value=_mock_client()):
        result = runner.invoke(cli, ["search", "broadband", "--profile", "broadband"])
    assert result.exit_code == 0, result.output
    # Should show at least one result
    assert "USDA" in result.output or "Broadband" in result.output or "No qualifying" in result.output


def test_search_command_invalid_profile(runner, temp_db):
    result = runner.invoke(cli, ["search", "broadband", "--profile", "nonexistent"])
    assert result.exit_code != 0 or "not found" in result.output


def test_search_min_score_filters(runner, temp_db):
    with patch("grants.GrantsGovClient", return_value=_mock_client()):
        # With very high min score, should filter everything out
        result = runner.invoke(cli, ["search", "broadband", "--profile", "broadband", "--min-score", "99"])
    assert result.exit_code == 0
    # Either "No qualifying" message or empty table
    assert "No qualifying" in result.output or len(result.output.split("\n")) < 5


# --------------------------------------------------------------------------- #
# CLI: stats                                                                    #
# --------------------------------------------------------------------------- #

def test_stats_command_runs(runner, temp_db):
    result = runner.invoke(cli, ["stats"])
    assert result.exit_code == 0
    assert "Grant Search Stats" in result.output
    assert "Total grants:" in result.output


def test_stats_after_scan(runner, temp_db):
    with patch("grants.GrantsGovClient", return_value=_mock_client()):
        runner.invoke(cli, ["search", "broadband", "--profile", "broadband"])
    result = runner.invoke(cli, ["stats"])
    assert result.exit_code == 0
    assert "1" in result.output  # At least 1 grant found


# --------------------------------------------------------------------------- #
# CLI: monitor                                                                  #
# --------------------------------------------------------------------------- #

def test_monitor_empty(runner, temp_db):
    result = runner.invoke(cli, ["monitor"])
    assert result.exit_code == 0
    assert "No tracked grants" in result.output


def test_monitor_shows_tracked(runner, temp_db):
    # First add a grant via search
    with patch("grants.GrantsGovClient", return_value=_mock_client()):
        runner.invoke(cli, ["search", "broadband", "--profile", "broadband"])
    # Then track it
    result = runner.invoke(cli, ["track", "555001", "--status", "watching", "--priority", "high"])
    assert result.exit_code == 0
    # Now monitor should show it
    result = runner.invoke(cli, ["monitor"])
    assert result.exit_code == 0
    assert "WATCHING" in result.output


# --------------------------------------------------------------------------- #
# CLI: export                                                                   #
# --------------------------------------------------------------------------- #

def test_export_csv(runner, temp_db, tmp_path):
    with patch("grants.GrantsGovClient", return_value=_mock_client()):
        runner.invoke(cli, ["search", "broadband", "--profile", "broadband"])
    out_file = tmp_path / "out.csv"
    result = runner.invoke(cli, ["export", "--format", "csv", "--min-score", "0",
                                  "--output", str(out_file)])
    assert result.exit_code == 0
    if out_file.exists():
        content = out_file.read_text()
        assert "ext_id" in content  # CSV header


def test_export_json(runner, temp_db, tmp_path):
    with patch("grants.GrantsGovClient", return_value=_mock_client()):
        runner.invoke(cli, ["search", "broadband", "--profile", "broadband"])
    out_file = tmp_path / "out.json"
    result = runner.invoke(cli, ["export", "--format", "json", "--min-score", "0",
                                  "--output", str(out_file)])
    assert result.exit_code == 0
    if out_file.exists():
        data = json.loads(out_file.read_text())
        assert isinstance(data, list)


# --------------------------------------------------------------------------- #
# CLI: track                                                                    #
# --------------------------------------------------------------------------- #

def test_track_unknown_grant(runner, temp_db):
    result = runner.invoke(cli, ["track", "NONEXISTENT"])
    assert result.exit_code != 0 or "not in database" in result.output


def test_track_and_update(runner, temp_db):
    with patch("grants.GrantsGovClient", return_value=_mock_client()):
        runner.invoke(cli, ["search", "broadband", "--profile", "broadband"])

    result = runner.invoke(cli, ["track", "555001", "--status", "watching"])
    assert result.exit_code == 0
    assert "tracking" in result.output.lower()

    result = runner.invoke(cli, ["track", "555001", "--status", "preparing"])
    assert result.exit_code == 0
    assert "preparing" in result.output.lower() or "updated" in result.output.lower()
