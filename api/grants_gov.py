"""Grants.gov REST API client.

Search endpoint  : POST https://apply07.grants.gov/grantsws/rest/opportunities/search
Detail endpoint  : POST https://apply07.grants.gov/grantsws/rest/opportunity/details
                   (form-encoded: oppId=<id>)
No authentication required for either endpoint.
"""
from __future__ import annotations

import re
import time
from typing import Any

import requests
from bs4 import BeautifulSoup

SEARCH_URL = "https://apply07.grants.gov/grantsws/rest/opportunities/search"
DETAIL_URL = "https://apply07.grants.gov/grantsws/rest/opportunity/details"

# Eligibility type IDs that include for-profit / small business
ELIGIBLE_TYPE_IDS = {
    "99",   # Unrestricted
    "12",   # Small Businesses
    "25",   # For-profit organizations other than small businesses
    "13",   # Individuals
    "11",   # Unrestricted (same as 99 in some records)
}

# IDs that definitively exclude for-profit entities
DISQUALIFY_TYPE_IDS = {
    "01",   # State Governments
    "00",   # State governments
    "02",   # County Governments
    "04",   # Special District Governments
    "05",   # Independent School Districts
    "06",   # State Controlled Institutions of Higher Education
    "07",   # Federally Recognized Native American Tribal Governments
    "08",   # Public/State Controlled Institutions of Higher Education
    "20",   # Private Institutions of Higher Education
    "21",   # Historically Black Colleges and Universities (HBCUs)
    "22",   # Tribally Controlled Colleges and Universities (TCCUs)
    "23",   # Alaska Native and Native Hawaiian Serving Institutions
    "26",   # Nonprofits
    "27",   # Non-profits having a 501(c)(3) status with the IRS
    "28",   # Nonprofits that do not have a 501(c)(3) status
}


class GrantsGovClient:
    """Thin wrapper around the grants.gov REST API."""

    def __init__(self, timeout: int = 30, rate_limit_delay: float = 0.5):
        self.timeout = timeout
        self.rate_limit_delay = rate_limit_delay
        self.session = requests.Session()
        self.session.headers.update({
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "GrantSearchAutomator/1.0",
        })

    def search(
        self,
        keyword: str,
        *,
        agencies: str = "",
        opp_statuses: str = "forecasted|posted",
        rows: int = 25,
        start: int = 0,
        sort_by: str = "openDate|desc",
    ) -> dict[str, Any]:
        """Search grants.gov. Returns raw API response dict."""
        payload = {
            "keyword": keyword,
            "oppStatuses": opp_statuses,
            "rows": rows,
            "startRecordNum": start,
            "sortBy": sort_by,
            "fundingCategories": "",
            "fundingInstruments": "",
            "eligibilities": "",
            "agencies": agencies,
        }
        resp = self.session.post(SEARCH_URL, json=payload, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def search_all(
        self,
        keyword: str,
        *,
        agencies: str = "",
        opp_statuses: str = "forecasted|posted",
        max_results: int = 200,
        page_size: int = 25,
    ) -> list[dict]:
        """Paginate through all results for a keyword."""
        hits: list[dict] = []
        start = 0
        while True:
            data = self.search(
                keyword,
                agencies=agencies,
                opp_statuses=opp_statuses,
                rows=page_size,
                start=start,
            )
            batch = data.get("oppHits", [])
            hits.extend(batch)
            total = data.get("hitCount", 0)
            start += len(batch)
            if start >= min(total, max_results) or not batch:
                break
            time.sleep(self.rate_limit_delay)
        return hits

    def detail(self, opp_id: str | int) -> dict[str, Any]:
        """Fetch full details for a single opportunity (form-POST)."""
        resp = self.session.post(
            DETAIL_URL,
            data={"oppId": str(opp_id)},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------ #
    # Normalization helpers                                                #
    # ------------------------------------------------------------------ #

    @staticmethod
    def parse_hit(hit: dict) -> dict:
        """Normalize a search-result hit to our internal schema."""
        return {
            "ext_id": str(hit.get("id", "")),
            "opp_number": hit.get("number", ""),
            "title": hit.get("title", ""),
            "agency_code": hit.get("agencyCode", ""),
            "agency_name": hit.get("agency", ""),
            "status": hit.get("oppStatus", "").lower(),
            "open_date": _parse_date(hit.get("openDate", "")),
            "close_date": _parse_date(hit.get("closeDate", "")),
            "cfda_codes": hit.get("cfdaList", []),
            "url": f"https://www.grants.gov/search-results-detail/{hit.get('id', '')}",
        }

    @staticmethod
    def parse_detail(data: dict) -> dict:
        """Extract enriched fields from the detail API response."""
        syn = data.get("synopsis", {})
        top_agency = data.get("topAgencyDetails", {})

        # Eligibility types
        applicant_types = syn.get("applicantTypes", [])
        eligibility_ids = {t["id"] for t in applicant_types}
        eligibility_desc = [t.get("description", "") for t in applicant_types]

        # Funding instruments
        instruments = syn.get("fundingInstruments", [])
        instrument_str = ", ".join(t.get("description", "") for t in instruments)

        # Category
        categories = syn.get("fundingActivityCategories", [])
        category_str = ", ".join(c.get("description", "") for c in categories)

        # Attachment count (folder count is a rough proxy)
        folders = data.get("synopsisAttachmentFolders", [])
        attachment_count = len(folders)

        # Description — strip HTML
        raw_desc = syn.get("synopsisDesc", "")
        description = _strip_html(raw_desc)

        # Applicant eligibility description
        elig_desc = syn.get("applicantEligibilityDesc", "") or ""
        elig_clean = _strip_html(elig_desc)
        full_eligibility = " | ".join(eligibility_desc)
        if elig_clean:
            full_eligibility = f"{full_eligibility} | {elig_clean}"

        return {
            "ext_id": str(data.get("id", "")),
            "opp_number": data.get("opportunityNumber", ""),
            "title": data.get("opportunityTitle", ""),
            "agency_code": syn.get("agencyCode", "") or top_agency.get("agencyCode", ""),
            "agency_name": top_agency.get("agencyName", "") or syn.get("agencyName", ""),
            "status": "posted",  # detail endpoint only returns active listings
            "open_date": _parse_date(syn.get("postingDateStr", "").replace("-", "/")[:10]),
            "close_date": _parse_date(syn.get("responseDateStr", "").replace("-", "/")[:10]),
            "award_floor": _int_or_none(syn.get("awardFloor")),
            "award_ceiling": _int_or_none(syn.get("awardCeiling")),
            "description": description,
            "eligibility_raw": full_eligibility,
            "eligibility_ids": list(eligibility_ids),
            "cfda_codes": [c.get("number", "") for c in data.get("cfdaInformation", [])],
            "funding_instrument": instrument_str,
            "category": category_str,
            "attachment_count": attachment_count,
            "url": f"https://www.grants.gov/search-results-detail/{data.get('id', '')}",
        }


# ------------------------------------------------------------------ #
# Private helpers                                                      #
# ------------------------------------------------------------------ #

def _parse_date(raw: str) -> str:
    """Convert MM/DD/YYYY or YYYY-MM-DD to ISO YYYY-MM-DD or return empty."""
    if not raw:
        return ""
    raw = raw.strip()
    # Already ISO
    if re.match(r"\d{4}-\d{2}-\d{2}", raw):
        return raw[:10]
    # MM/DD/YYYY
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", raw)
    if m:
        mo, day, yr = m.groups()
        return f"{yr}-{int(mo):02d}-{int(day):02d}"
    return raw


def _int_or_none(val) -> int | None:
    if val is None:
        return None
    try:
        return int(str(val).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _strip_html(html: str) -> str:
    """Strip HTML tags and normalize whitespace."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(separator=" ")
    return re.sub(r"\s+", " ", text).strip()
