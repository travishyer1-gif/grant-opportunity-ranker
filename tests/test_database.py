"""Tests for database CRUD operations and profile management."""
import json
import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from ulid import ULID

from database.models import Base, Grant, GrantScore, SearchProfile, TrackedGrant
from database.engine import init_db, get_session
from database.seed import seed


@pytest.fixture
def engine():
    """In-memory SQLite engine for tests."""
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    return eng


@pytest.fixture
def session(engine):
    Session = sessionmaker(bind=engine)
    with Session() as s:
        yield s


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# SearchProfile CRUD                                                            #
# --------------------------------------------------------------------------- #

def test_seed_creates_profiles(engine):
    seed(engine)
    Session = get_session(engine)
    with Session() as s:
        profiles = s.query(SearchProfile).all()
        names = {p.name for p in profiles}
        assert "broadband" in names
        assert "automation" in names


def test_seed_is_idempotent(engine):
    seed(engine)
    seed(engine)  # second call should not duplicate
    Session = get_session(engine)
    with Session() as s:
        count = s.query(SearchProfile).filter_by(name="broadband").count()
        assert count == 1


def test_profile_keywords_are_json(engine):
    seed(engine)
    Session = get_session(engine)
    with Session() as s:
        prof = s.query(SearchProfile).filter_by(name="broadband").first()
        keywords = json.loads(prof.keywords)
        assert isinstance(keywords, list)
        assert "broadband" in keywords


def test_profile_agencies_are_json(engine):
    seed(engine)
    Session = get_session(engine)
    with Session() as s:
        prof = s.query(SearchProfile).filter_by(name="automation").first()
        agencies = json.loads(prof.agencies)
        assert "SBA" in agencies


# --------------------------------------------------------------------------- #
# Grant CRUD                                                                    #
# --------------------------------------------------------------------------- #

def test_insert_grant(session):
    now = _now()
    g = Grant(
        id=str(ULID()),
        ext_id="12345",
        opp_number="TEST-001",
        title="Test Broadband Grant",
        agency_code="USDA",
        agency_name="USDA Rural Development",
        status="posted",
        award_ceiling=1_000_000,
        first_seen=now,
        updated_at=now,
    )
    session.add(g)
    session.commit()

    fetched = session.query(Grant).filter_by(ext_id="12345").first()
    assert fetched is not None
    assert fetched.title == "Test Broadband Grant"
    assert fetched.award_ceiling == 1_000_000


def test_grant_unique_ext_id(session):
    now = _now()
    g1 = Grant(id=str(ULID()), ext_id="DUP001", title="A", first_seen=now, updated_at=now)
    g2 = Grant(id=str(ULID()), ext_id="DUP001", title="B", first_seen=now, updated_at=now)
    session.add(g1)
    session.commit()
    session.add(g2)
    with pytest.raises(Exception):
        session.commit()


def test_grant_cascade_delete_score(session):
    now = _now()
    g = Grant(id=str(ULID()), ext_id="CASCADE01", title="X", first_seen=now, updated_at=now)
    session.add(g)
    session.flush()
    s = GrantScore(
        id=str(ULID()), grant_id="CASCADE01",
        fit_score=70, value_score=60, ease_score=80, overall_score=70,
        scored_at=now,
    )
    session.add(s)
    session.commit()

    session.delete(g)
    session.commit()

    assert session.query(GrantScore).filter_by(grant_id="CASCADE01").count() == 0


# --------------------------------------------------------------------------- #
# GrantScore CRUD                                                               #
# --------------------------------------------------------------------------- #

def test_insert_score(session):
    now = _now()
    g = Grant(id=str(ULID()), ext_id="SC001", title="Scored Grant", first_seen=now, updated_at=now)
    session.add(g)
    session.flush()

    score = GrantScore(
        id=str(ULID()),
        grant_id="SC001",
        fit_score=75.0,
        value_score=65.0,
        ease_score=80.0,
        overall_score=73.5,
        qualified=1,
        scored_at=now,
    )
    session.add(score)
    session.commit()

    fetched = session.query(GrantScore).filter_by(grant_id="SC001").first()
    assert fetched.fit_score == 75.0
    assert fetched.qualified == 1


def test_score_details_json(session):
    now = _now()
    g = Grant(id=str(ULID()), ext_id="SC002", title="G2", first_seen=now, updated_at=now)
    session.add(g)
    session.flush()

    details = {"keyword_hits": {"broadband": 10}, "geo_score": 90}
    score = GrantScore(
        id=str(ULID()), grant_id="SC002",
        fit_score=70, value_score=60, ease_score=80, overall_score=70,
        fit_details=json.dumps(details),
        scored_at=now,
    )
    session.add(score)
    session.commit()

    fetched = session.query(GrantScore).filter_by(grant_id="SC002").first()
    loaded = json.loads(fetched.fit_details)
    assert loaded["keyword_hits"]["broadband"] == 10


# --------------------------------------------------------------------------- #
# TrackedGrant CRUD                                                             #
# --------------------------------------------------------------------------- #

def test_track_grant(session):
    now = _now()
    g = Grant(id=str(ULID()), ext_id="TR001", title="Tracked", first_seen=now, updated_at=now)
    session.add(g)
    session.flush()

    t = TrackedGrant(
        id=str(ULID()), grant_id="TR001",
        status="watching", priority="high",
        created_at=now, updated_at=now,
    )
    session.add(t)
    session.commit()

    fetched = session.query(TrackedGrant).filter_by(grant_id="TR001").first()
    assert fetched.status == "watching"
    assert fetched.priority == "high"


def test_tracked_status_update(session):
    now = _now()
    g = Grant(id=str(ULID()), ext_id="TR002", title="Tracked 2", first_seen=now, updated_at=now)
    session.add(g)
    t = TrackedGrant(
        id=str(ULID()), grant_id="TR002",
        status="watching", created_at=now, updated_at=now,
    )
    session.add(t)
    session.commit()

    t.status = "preparing"
    session.commit()

    updated = session.query(TrackedGrant).filter_by(grant_id="TR002").first()
    assert updated.status == "preparing"
