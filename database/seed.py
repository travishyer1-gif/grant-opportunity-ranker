"""Seed the database with default search profiles."""
import json
from datetime import datetime, timezone

from ulid import ULID

from .engine import get_session, init_db
from .models import SearchProfile


PROFILES = [
    {
        "name": "broadband",
        "keywords": [
            "broadband", "wireless internet", "rural connectivity",
            "telecommunications infrastructure", "fixed wireless",
            "internet service provider", "digital equity",
            "broadband deployment", "last mile",
        ],
        "agencies": ["USDA", "FCC", "DOC-NTIA", "DOC-EDA", "SBA"],
        "eligibility_types": ["small business", "for-profit", "unrestricted"],
        "min_award": 25000,
        "max_award": None,
        "geographic_focus": "California",
        "industry": "telecommunications",
    },
    {
        "name": "automation",
        "keywords": [
            "artificial intelligence", "small business innovation",
            "SBIR", "STTR", "automation", "machine learning",
            "technology development", "software",
        ],
        "agencies": ["SBA", "NSF", "DOE", "DOC-NIST", "DOD"],
        "eligibility_types": ["small business", "SBIR", "STTR"],
        "min_award": 10000,
        "max_award": None,
        "geographic_focus": "United States",
        "industry": "technology",
    },
]


def seed(engine=None):
    """Insert default profiles if they don't exist yet."""
    init_db(engine)
    Session = get_session(engine)
    now = datetime.now(timezone.utc).isoformat()

    with Session() as session:
        for profile_data in PROFILES:
            existing = (
                session.query(SearchProfile)
                .filter_by(name=profile_data["name"])
                .first()
            )
            if existing:
                continue

            profile = SearchProfile(
                id=str(ULID()),
                name=profile_data["name"],
                keywords=json.dumps(profile_data["keywords"]),
                agencies=json.dumps(profile_data["agencies"]),
                eligibility_types=json.dumps(profile_data["eligibility_types"]),
                min_award=profile_data.get("min_award"),
                max_award=profile_data.get("max_award"),
                geographic_focus=profile_data.get("geographic_focus"),
                industry=profile_data.get("industry"),
                is_active=1,
                created_at=now,
                updated_at=now,
            )
            session.add(profile)
        session.commit()
        print("✓ Search profiles seeded")
