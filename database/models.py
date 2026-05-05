"""SQLAlchemy ORM models."""
from sqlalchemy import (
    Column, Float, Index, Integer, String, Text,
    ForeignKey, UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


class SearchProfile(Base):
    __tablename__ = "search_profiles"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False, unique=True)
    keywords = Column(Text, nullable=False)          # JSON array
    agencies = Column(Text)                           # JSON array
    eligibility_types = Column(Text)                  # JSON array
    min_award = Column(Integer)
    max_award = Column(Integer)
    geographic_focus = Column(String)
    industry = Column(String)
    is_active = Column(Integer, default=1)
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)

    grants = relationship("Grant", back_populates="profile")


class Grant(Base):
    __tablename__ = "grants"
    __table_args__ = (
        Index("idx_grants_ext_id", "ext_id"),
        Index("idx_grants_status", "status"),
        Index("idx_grants_close_date", "close_date"),
    )

    id = Column(String, primary_key=True)
    ext_id = Column(String, nullable=False, unique=True)  # grants.gov ID
    opp_number = Column(String)
    title = Column(String, nullable=False)
    agency_code = Column(String)
    agency_name = Column(String)
    status = Column(String)           # posted, forecasted, closed
    open_date = Column(String)
    close_date = Column(String)
    award_floor = Column(Integer)
    award_ceiling = Column(Integer)
    description = Column(Text)
    eligibility_raw = Column(Text)
    cfda_codes = Column(Text)         # JSON array
    funding_instrument = Column(String)
    category = Column(String)
    attachment_count = Column(Integer)
    url = Column(String)
    raw_data = Column(Text)           # full API response JSON
    profile_id = Column(String, ForeignKey("search_profiles.id"))
    first_seen = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)

    profile = relationship("SearchProfile", back_populates="grants")
    score = relationship("GrantScore", back_populates="grant", uselist=False,
                         cascade="all, delete-orphan")
    tracked = relationship("TrackedGrant", back_populates="grant",
                           cascade="all, delete-orphan")


class GrantScore(Base):
    __tablename__ = "grant_scores"
    __table_args__ = (
        Index("idx_scores_overall", "overall_score"),
    )

    id = Column(String, primary_key=True)
    grant_id = Column(String, ForeignKey("grants.ext_id"), nullable=False)
    fit_score = Column(Float, nullable=False)
    value_score = Column(Float, nullable=False)
    ease_score = Column(Float, nullable=False)
    overall_score = Column(Float, nullable=False)
    fit_details = Column(Text)        # JSON
    value_details = Column(Text)      # JSON
    ease_details = Column(Text)       # JSON
    qualified = Column(Integer, default=1)
    disqualify_reason = Column(Text)
    scored_at = Column(String, nullable=False)

    grant = relationship("Grant", back_populates="score")


class TrackedGrant(Base):
    __tablename__ = "tracked_grants"
    __table_args__ = (
        Index("idx_tracked_status", "status"),
    )

    id = Column(String, primary_key=True)
    grant_id = Column(String, ForeignKey("grants.ext_id"), nullable=False)
    status = Column(String, default="watching")  # watching,preparing,applied,won,lost,expired
    notes = Column(Text)
    deadline_alert_sent = Column(Integer, default=0)
    priority = Column(String, default="normal")  # low, normal, high
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)

    grant = relationship("Grant", back_populates="tracked")
