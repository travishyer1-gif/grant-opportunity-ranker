#!/usr/bin/env python3
"""Grant Search Automator — main CLI entry point.

Usage:
    python grants.py search <keyword> [options]
    python grants.py scan [--profile broadband|automation] [options]
    python grants.py detail <grant_id>
    python grants.py monitor
    python grants.py stats
    python grants.py export [--format csv|json]
    python grants.py track <ext_id> [--status watching|preparing|applied|won|lost|expired]
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path

import click
from tabulate import tabulate
from ulid import ULID

# Local imports
from api.grants_gov import GrantsGovClient
from database.engine import get_engine, get_session, init_db
from database.models import Grant, GrantScore, SearchProfile, TrackedGrant
from database.seed import seed
from scoring.composite import score_grant

# ------------------------------------------------------------------ #
# Helpers                                                              #
# ------------------------------------------------------------------ #

def _get_engine():
    engine = get_engine()
    init_db(engine)
    seed(engine)
    return engine


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fmt_award(floor, ceiling) -> str:
    def f(n):
        if n is None:
            return "?"
        if n >= 1_000_000:
            return f"${n/1_000_000:.1f}M"
        if n >= 1_000:
            return f"${n/1_000:.0f}K"
        return f"${n}"
    if floor and ceiling and floor != ceiling:
        return f"{f(floor)}-{f(ceiling)}"
    if ceiling:
        return f"up to {f(ceiling)}"
    if floor:
        return f"≥{f(floor)}"
    return "N/A"


def _days_label(close_date: str | None) -> str:
    if not close_date:
        return "ongoing"
    try:
        close = datetime.fromisoformat(close_date[:10]).date()
        today = datetime.now(timezone.utc).date()
        days = (close - today).days
        if days < 0:
            return "CLOSED"
        return str(days) + "d"
    except ValueError:
        return close_date[:10] if close_date else "?"


def _get_profile(session, profile_name: str) -> SearchProfile | None:
    return session.query(SearchProfile).filter_by(name=profile_name, is_active=1).first()


def _upsert_grant(session, parsed: dict, profile_id: str) -> Grant:
    """Insert or update a grant record. Returns the Grant ORM object."""
    existing = session.query(Grant).filter_by(ext_id=parsed["ext_id"]).first()
    now = _now()

    if existing:
        # Update mutable fields
        for field in ["title", "agency_code", "agency_name", "status",
                      "open_date", "close_date", "award_floor", "award_ceiling",
                      "description", "eligibility_raw", "cfda_codes",
                      "funding_instrument", "category", "attachment_count",
                      "url", "raw_data"]:
            val = parsed.get(field)
            if val is not None:
                setattr(existing, field, val if not isinstance(val, list)
                        else json.dumps(val))
        existing.updated_at = now
        return existing
    else:
        grant = Grant(
            id=str(ULID()),
            ext_id=parsed["ext_id"],
            opp_number=parsed.get("opp_number", ""),
            title=parsed.get("title", ""),
            agency_code=parsed.get("agency_code", ""),
            agency_name=parsed.get("agency_name", ""),
            status=parsed.get("status", ""),
            open_date=parsed.get("open_date", ""),
            close_date=parsed.get("close_date", ""),
            award_floor=parsed.get("award_floor"),
            award_ceiling=parsed.get("award_ceiling"),
            description=parsed.get("description", ""),
            eligibility_raw=parsed.get("eligibility_raw", ""),
            cfda_codes=json.dumps(parsed.get("cfda_codes", [])),
            funding_instrument=parsed.get("funding_instrument", ""),
            category=parsed.get("category", ""),
            attachment_count=parsed.get("attachment_count"),
            url=parsed.get("url", ""),
            raw_data=parsed.get("raw_data", ""),
            profile_id=profile_id,
            first_seen=now,
            updated_at=now,
        )
        session.add(grant)
        return grant


def _upsert_score(session, grant: Grant, profile: SearchProfile) -> GrantScore:
    """Score a grant and persist/update the score."""
    # Build the dict the scorer expects
    grant_dict = {
        "ext_id": grant.ext_id,
        "title": grant.title,
        "description": grant.description or "",
        "eligibility_raw": grant.eligibility_raw or "",
        "eligibility_ids": [],  # not stored separately
        "status": grant.status,
        "award_floor": grant.award_floor,
        "award_ceiling": grant.award_ceiling,
        "funding_instrument": grant.funding_instrument or "",
        "category": grant.category or "",
        "attachment_count": grant.attachment_count,
        "close_date": grant.close_date,
    }
    profile_dict = {
        "geographic_focus": profile.geographic_focus,
        "industry": profile.industry,
        "eligibility_types": profile.eligibility_types or "[]",
        "min_award": profile.min_award,
    }
    scored = score_grant(grant_dict, profile_dict)

    existing = session.query(GrantScore).filter_by(grant_id=grant.ext_id).first()
    if existing:
        for field in ["fit_score", "value_score", "ease_score", "overall_score",
                      "fit_details", "value_details", "ease_details",
                      "qualified", "disqualify_reason", "scored_at"]:
            setattr(existing, field, scored[field])
        return existing
    else:
        gs = GrantScore(**scored)
        session.add(gs)
        return gs


def _fetch_and_score_keyword(
    session, client: GrantsGovClient, keyword: str,
    profile: SearchProfile, *, limit: int = 25, agency_filter: str = "",
    opp_statuses: str = "forecasted|posted"
) -> list[tuple[Grant, GrantScore]]:
    """Fetch, store, and score grants for one keyword. Returns (Grant, GrantScore) pairs."""
    hits = client.search_all(
        keyword,
        agencies=agency_filter,
        opp_statuses=opp_statuses,
        max_results=limit,
    )

    results = []
    for hit in hits:
        parsed = client.parse_hit(hit)
        if not parsed["ext_id"]:
            continue

        # Try to enrich with detail endpoint
        try:
            detail_data = client.detail(parsed["ext_id"])
            enriched = client.parse_detail(detail_data)
            # Merge — detail takes priority
            parsed.update({k: v for k, v in enriched.items() if v})
            parsed["raw_data"] = json.dumps(detail_data)
        except Exception:
            parsed["raw_data"] = json.dumps(hit)

        grant = _upsert_grant(session, parsed, profile.id)
        score = _upsert_score(session, grant, profile)
        results.append((grant, score))

    session.commit()
    return results


def _print_table(rows: list[tuple[Grant, GrantScore]], min_score: float = 50.0):
    """Print results as a formatted table."""
    table_data = []
    for g, s in rows:
        if s.overall_score < min_score or not s.qualified:
            continue
        table_data.append([
            f"{int(s.overall_score):3d}",
            g.close_date[:10] if g.close_date else "ongoing",
            (g.agency_code or "")[:8],
            _fmt_award(g.award_floor, g.award_ceiling),
            g.title[:60] + ("…" if len(g.title) > 60 else ""),
            g.ext_id,
        ])

    if not table_data:
        click.echo("No qualifying grants found (score ≥ {:.0f}).".format(min_score))
        return

    # Sort by score descending
    table_data.sort(key=lambda r: -int(r[0]))
    click.echo(tabulate(
        table_data,
        headers=["Score", "Deadline", "Agency", "Award", "Title", "ID"],
        tablefmt="simple",
        colalign=("right", "left", "left", "left", "left", "left"),
    ))
    click.echo(f"\n{len(table_data)} grant(s) shown.")


# ------------------------------------------------------------------ #
# CLI                                                                  #
# ------------------------------------------------------------------ #

@click.group()
def cli():
    """Grant Search Automator — find and track government grant opportunities."""
    pass


@cli.command("search")
@click.argument("keyword")
@click.option("--agency", default="", help="Filter by agency code(s), comma-separated")
@click.option("--min-award", default=0, type=int, help="Minimum award amount")
@click.option("--status", default="forecasted|posted", help="Opportunity status filter")
@click.option("--profile", default="broadband", help="Profile to score against (broadband|automation)")
@click.option("--days", default=0, type=int, help="Only grants posted in last N days")
@click.option("--min-score", default=50.0, type=float, help="Minimum relevance score")
@click.option("--limit", default=25, type=int, help="Max results to fetch")
def search_cmd(keyword, agency, min_award, status, profile, days, min_score, limit):
    """Search grants.gov for a keyword and score results."""
    engine = _get_engine()
    Session = get_session(engine)
    client = GrantsGovClient()

    with Session() as session:
        prof = _get_profile(session, profile)
        if not prof:
            click.echo(f"Profile '{profile}' not found. Use 'broadband' or 'automation'.", err=True)
            sys.exit(1)

        click.echo(f"🔍 Searching grants.gov: '{keyword}' (profile: {profile})...")
        results = _fetch_and_score_keyword(
            session, client, keyword, prof,
            limit=limit, agency_filter=agency, opp_statuses=status
        )

        # Apply min-award filter
        if min_award:
            results = [(g, s) for g, s in results
                       if (g.award_ceiling or 0) >= min_award or (g.award_floor or 0) >= min_award]

        click.echo()
        _print_table(results, min_score=min_score)


@cli.command("scan")
@click.option("--profile", default=None, help="Profile to scan (default: all active)")
@click.option("--min-score", default=50.0, type=float, help="Minimum relevance score")
@click.option("--limit", default=20, type=int, help="Max results per keyword")
@click.option("--agency", default="", help="Filter by agency code(s)")
@click.option("--status", default="forecasted|posted", help="Opportunity status filter")
def scan_cmd(profile, min_score, limit, agency, status):
    """Run all saved search profiles and find new matching grants."""
    engine = _get_engine()
    Session = get_session(engine)
    client = GrantsGovClient()

    with Session() as session:
        if profile:
            profiles = [_get_profile(session, profile)]
            if not profiles[0]:
                click.echo(f"Profile '{profile}' not found.", err=True)
                sys.exit(1)
        else:
            profiles = session.query(SearchProfile).filter_by(is_active=1).all()

        all_results: dict[str, list] = {}

        for prof in profiles:
            keywords = json.loads(prof.keywords or "[]")
            prof_agency = "|".join(json.loads(prof.agencies or "[]"))
            effective_agency = agency or prof_agency

            click.echo(f"\n📡 Profile: {prof.name.upper()}")
            click.echo(f"   Keywords: {', '.join(keywords[:5])}{'...' if len(keywords) > 5 else ''}")
            click.echo(f"   Agencies: {effective_agency or 'all'}")
            click.echo()

            combined: dict[str, tuple] = {}  # ext_id → (grant, score)

            for kw in keywords:
                click.echo(f"   → {kw}...", nl=False)
                try:
                    results = _fetch_and_score_keyword(
                        session, client, kw, prof,
                        limit=limit, agency_filter=effective_agency, opp_statuses=status
                    )
                    new_count = sum(1 for g, s in results
                                   if s.overall_score >= min_score and s.qualified)
                    click.echo(f" {len(results)} found, {new_count} qualifying")
                    for g, s in results:
                        if g.ext_id not in combined:
                            combined[g.ext_id] = (g, s)
                except Exception as e:
                    click.echo(f" ERROR: {e}")

            all_results[prof.name] = list(combined.values())

        # Print consolidated results per profile
        for prof_name, results in all_results.items():
            click.echo(f"\n{'='*70}")
            click.echo(f"  RESULTS — {prof_name.upper()}")
            click.echo(f"{'='*70}")
            _print_table(results, min_score=min_score)


@cli.command("detail")
@click.argument("grant_id")
def detail_cmd(grant_id):
    """Show full details for a grant (use grants.gov ID or DB ext_id)."""
    engine = _get_engine()
    Session = get_session(engine)
    client = GrantsGovClient()

    with Session() as session:
        # Check DB first
        grant = session.query(Grant).filter_by(ext_id=grant_id).first()

        # Fresh fetch from API
        click.echo(f"🔎 Fetching details for {grant_id}...")
        try:
            data = client.detail(grant_id)
            parsed = client.parse_detail(data)
        except Exception as e:
            if grant:
                click.echo(f"API error ({e}), showing cached data.")
                parsed = {}
            else:
                click.echo(f"Error fetching grant: {e}", err=True)
                sys.exit(1)

        title = parsed.get("title") or (grant.title if grant else "Unknown")
        desc = parsed.get("description") or (grant.description if grant else "")
        elig = parsed.get("eligibility_raw") or (grant.eligibility_raw if grant else "")
        floor = parsed.get("award_floor") or (grant.award_floor if grant else None)
        ceiling = parsed.get("award_ceiling") or (grant.award_ceiling if grant else None)
        close_date = parsed.get("close_date") or (grant.close_date if grant else "")
        open_date = parsed.get("open_date") or (grant.open_date if grant else "")
        agency = parsed.get("agency_name") or (grant.agency_name if grant else "")
        instrument = parsed.get("funding_instrument") or (grant.funding_instrument if grant else "")
        attachment_count = parsed.get("attachment_count")
        url = parsed.get("url") or (grant.url if grant else "")

        click.echo()
        click.echo("=" * 72)
        click.echo(f"  {title}")
        click.echo("=" * 72)
        click.echo(f"  Agency:      {agency}")
        click.echo(f"  Award:       {_fmt_award(floor, ceiling)}")
        click.echo(f"  Open Date:   {open_date}")
        click.echo(f"  Deadline:    {close_date} ({_days_label(close_date)} left)")
        click.echo(f"  Instrument:  {instrument}")
        click.echo(f"  Attachments: {attachment_count}")
        click.echo(f"  URL:         {url}")
        click.echo()

        if desc:
            click.echo("── Description ─────────────────────────────────────────────────────")
            # Word-wrap at 70 chars
            words = desc.split()
            line = "  "
            for word in words:
                if len(line) + len(word) + 1 > 72:
                    click.echo(line)
                    line = "  " + word
                else:
                    line += (" " if line.strip() else "") + word
            if line.strip():
                click.echo(line)
            click.echo()

        if elig:
            click.echo("── Eligibility ──────────────────────────────────────────────────────")
            click.echo(f"  {elig[:400]}{'...' if len(elig) > 400 else ''}")
            click.echo()

        # Score if we have it
        if grant and grant.score:
            s = grant.score
            click.echo("── Score Breakdown ──────────────────────────────────────────────────")
            click.echo(f"  Overall:   {int(s.overall_score):3d}  (qualified: {'YES' if s.qualified else 'NO'})")
            click.echo(f"  Fit:       {int(s.fit_score):3d}  {_fmt_details(s.fit_details)}")
            click.echo(f"  Value:     {int(s.value_score):3d}  {_fmt_details(s.value_details)}")
            click.echo(f"  Ease:      {int(s.ease_score):3d}  {_fmt_details(s.ease_details)}")
            if s.disqualify_reason:
                click.echo(f"  ⚠️  {s.disqualify_reason}")
            click.echo()


def _fmt_details(details_json: str) -> str:
    if not details_json:
        return ""
    try:
        d = json.loads(details_json)
        bits = []
        for k, v in d.items():
            if k.endswith("_score") or k == "award_note" or k == "complexity_note" or k == "instrument":
                bits.append(f"{k}={v}")
        return "  [" + ", ".join(str(b) for b in bits[:4]) + "]"
    except Exception:
        return ""


@cli.command("monitor")
@click.option("--min-score", default=0.0, type=float, help="Min score to show")
def monitor_cmd(min_score):
    """Show all tracked grants grouped by status with deadline countdown."""
    engine = _get_engine()
    Session = get_session(engine)

    with Session() as session:
        tracked = session.query(TrackedGrant).all()
        if not tracked:
            click.echo("No tracked grants. Use `grants.py track <ext_id>` to start tracking.")
            return

        by_status: dict[str, list] = {}
        for t in tracked:
            st = t.status or "watching"
            by_status.setdefault(st, []).append(t)

        STATUS_EMOJI = {
            "preparing": "⏰",
            "watching": "👀",
            "applied": "📬",
            "won": "🏆",
            "lost": "❌",
            "expired": "🗓️",
        }

        for status in ["preparing", "watching", "applied", "won", "lost", "expired"]:
            items = by_status.get(status, [])
            if not items:
                continue
            emoji = STATUS_EMOJI.get(status, "•")
            click.echo(f"\n{emoji} {status.upper()} ({len(items)})")
            for t in items:
                g = t.grant
                if g is None:
                    continue
                days = _days_label(g.close_date)
                score_str = ""
                if g.score:
                    score_str = f"  score={int(g.score.overall_score)}"
                priority_str = f" — {t.priority} priority" if t.priority != "normal" else ""
                notes_str = f"\n    Note: {t.notes}" if t.notes else ""
                click.echo(f"  {g.title[:55]} — {days}{priority_str}{score_str}{notes_str}")


@cli.command("stats")
def stats_cmd():
    """Summary statistics: total found, qualified, deadlines."""
    engine = _get_engine()
    Session = get_session(engine)

    with Session() as session:
        total_grants = session.query(Grant).count()
        total_scored = session.query(GrantScore).count()
        qualified = session.query(GrantScore).filter_by(qualified=1).count()
        high_score = session.query(GrantScore).filter(GrantScore.overall_score >= 70).count()
        tracked = session.query(TrackedGrant).count()
        profiles = session.query(SearchProfile).filter_by(is_active=1).count()

        # Upcoming deadlines
        from datetime import date as date_cls
        today_str = datetime.now(timezone.utc).date().isoformat()
        upcoming = (
            session.query(Grant)
            .join(GrantScore, Grant.ext_id == GrantScore.grant_id)
            .filter(
                Grant.close_date >= today_str,
                GrantScore.qualified == 1,
                GrantScore.overall_score >= 50,
            )
            .order_by(Grant.close_date)
            .limit(5)
            .all()
        )

        click.echo("\n📊 Grant Search Stats")
        click.echo("─" * 40)
        click.echo(f"  Active profiles:   {profiles}")
        click.echo(f"  Total grants:      {total_grants}")
        click.echo(f"  Scored:            {total_scored}")
        click.echo(f"  Qualified (≥50):   {qualified}")
        click.echo(f"  High score (≥70):  {high_score}")
        click.echo(f"  Tracked:           {tracked}")

        if upcoming:
            click.echo("\n📅 Next Deadlines (qualified grants)")
            click.echo("─" * 40)
            for g in upcoming:
                days = _days_label(g.close_date)
                score = int(g.score.overall_score) if g.score else "?"
                click.echo(f"  [{score:3}] {days:>6}  {g.title[:45]}")


@cli.command("export")
@click.option("--format", "fmt", default="csv", type=click.Choice(["csv", "json"]),
              help="Export format")
@click.option("--min-score", default=50.0, type=float, help="Min score to include")
@click.option("--output", default=None, help="Output file path (default: stdout)")
def export_cmd(fmt, min_score, output):
    """Export qualified grants to CSV or JSON."""
    engine = _get_engine()
    Session = get_session(engine)

    with Session() as session:
        rows = (
            session.query(Grant)
            .join(GrantScore, Grant.ext_id == GrantScore.grant_id)
            .filter(
                GrantScore.qualified == 1,
                GrantScore.overall_score >= min_score,
            )
            .order_by(GrantScore.overall_score.desc())
            .all()
        )

        if not rows:
            click.echo("No qualifying grants to export.")
            return

        if fmt == "json":
            out = []
            for g in rows:
                s = g.score
                out.append({
                    "ext_id": g.ext_id,
                    "title": g.title,
                    "agency": g.agency_name,
                    "status": g.status,
                    "close_date": g.close_date,
                    "award_floor": g.award_floor,
                    "award_ceiling": g.award_ceiling,
                    "overall_score": s.overall_score if s else None,
                    "fit_score": s.fit_score if s else None,
                    "value_score": s.value_score if s else None,
                    "ease_score": s.ease_score if s else None,
                    "url": g.url,
                })
            content = json.dumps(out, indent=2)
        else:
            buf = StringIO()
            writer = csv.writer(buf)
            writer.writerow(["ext_id", "title", "agency", "status", "close_date",
                             "award_floor", "award_ceiling", "overall_score",
                             "fit_score", "value_score", "ease_score", "url"])
            for g in rows:
                s = g.score
                writer.writerow([
                    g.ext_id, g.title, g.agency_name, g.status, g.close_date,
                    g.award_floor, g.award_ceiling,
                    s.overall_score if s else "",
                    s.fit_score if s else "",
                    s.value_score if s else "",
                    s.ease_score if s else "",
                    g.url,
                ])
            content = buf.getvalue()

        if output:
            Path(output).write_text(content)
            click.echo(f"✓ Exported {len(rows)} grants to {output}")
        else:
            click.echo(content)


@cli.command("track")
@click.argument("ext_id")
@click.option("--status", default="watching",
              type=click.Choice(["watching", "preparing", "applied", "won", "lost", "expired"]))
@click.option("--priority", default="normal",
              type=click.Choice(["low", "normal", "high"]))
@click.option("--notes", default=None, help="Notes about this grant")
def track_cmd(ext_id, status, priority, notes):
    """Add or update a grant in your tracked list."""
    engine = _get_engine()
    Session = get_session(engine)

    with Session() as session:
        grant = session.query(Grant).filter_by(ext_id=ext_id).first()
        if not grant:
            click.echo(f"Grant {ext_id} not in database. Run `search` or `scan` first.", err=True)
            sys.exit(1)

        existing = session.query(TrackedGrant).filter_by(grant_id=ext_id).first()
        now = _now()
        if existing:
            existing.status = status
            existing.priority = priority
            if notes:
                existing.notes = notes
            existing.updated_at = now
            click.echo(f"✓ Updated tracking for '{grant.title[:50]}' → {status}")
        else:
            t = TrackedGrant(
                id=str(ULID()),
                grant_id=ext_id,
                status=status,
                priority=priority,
                notes=notes,
                created_at=now,
                updated_at=now,
            )
            session.add(t)
            click.echo(f"✓ Now tracking '{grant.title[:50]}' as {status}")
        session.commit()


if __name__ == "__main__":
    cli()
