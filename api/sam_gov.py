"""SAM.gov API client — stub.

SAM.gov requires a free API key from https://sam.gov/content/entity-registration
Once you have a key, set: SAMGOV_API_KEY=your_key_here

This client will enrich grants with SAM.gov contractor/entity data.
"""
import os


class SamGovClient:
    """Stub SAM.gov client. Requires API key to activate."""

    BASE_URL = "https://api.sam.gov/prod/opportunities/v2/search"

    def __init__(self):
        self.api_key = os.environ.get("SAMGOV_API_KEY")

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def search(self, keyword: str, limit: int = 10) -> list[dict]:
        if not self.available:
            return []
        raise NotImplementedError(
            "SAM.gov client not yet implemented. Set SAMGOV_API_KEY and implement."
        )
