# Grant Opportunity Ranker

A Python CLI that searches Grants.gov for government grant opportunities, scores them across three dimensions, and tracks qualified opportunities in a local SQLite database.

The project is built around a simple operating question: "Which grants are worth reading deeply today?"

## Why It Exists

Grant searches are usually noisy. A useful first pass needs to answer three questions fast:

- **Fit:** Is the applicant likely eligible?
- **Value:** Is the award large enough to justify the work?
- **Ease:** Is the deadline and application burden realistic?

This CLI turns those checks into a repeatable scoring system with saved search profiles and exportable results.

---

## Setup

```bash
cd grant-opportunity-ranker
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

No API keys required for grants.gov search.

---

## Quick Start

```bash
# Scan all keywords for the broadband infrastructure profile
python grants.py scan --profile broadband

# Scan for the AI/automation profile
python grants.py scan --profile automation

# Search a specific keyword
python grants.py search broadband --profile broadband

# Get full details on a specific grant (use the grants.gov ID)
python grants.py detail 123456

# See what you're tracking
python grants.py monitor

# Summary stats
python grants.py stats
```

---

## All Commands

### `search <keyword>`
Search grants.gov for a keyword, score results, and store matches.

```bash
python grants.py search broadband --profile broadband --limit 20
python grants.py search "artificial intelligence" --profile automation
python grants.py search "rural connectivity" --agency USDA --min-award 100000
python grants.py search broadband --status posted --min-score 60
```

Options:
- `--profile` — which profile to score against (`broadband` or `automation`)
- `--agency` — filter by agency code (e.g. `USDA`, `SBA`, `NSF`)
- `--min-award` — minimum award amount in dollars
- `--status` — `posted`, `forecasted`, or `forecasted|posted`
- `--min-score` — minimum overall score to display (default: 50)
- `--limit` — max results per search (default: 25)

---

### `scan`
Run all saved search profiles, deduplicate, and show ranked results.

```bash
python grants.py scan --profile broadband
python grants.py scan --profile automation --limit 15
python grants.py scan  # runs both profiles
```

---

### `detail <grant_id>`
Show full details for a specific grant using its grants.gov ID.

```bash
python grants.py detail 361526
```

Shows: full description, eligibility, award range, score breakdown, attachments, deadlines, and direct URL.

---

### `monitor`
Show all tracked grants grouped by status with countdown to deadline.

```bash
python grants.py monitor
```

Output:
```
⏰ PREPARING (1)
  ReConnect Broadband Program — 89d — high priority

👀 WATCHING (2)
  BEAD Last Mile Connectivity — 105d
  SBIR Phase I AI Grant — 42d  score=74
```

---

### `track <ext_id>`
Add or update a grant in your tracked list.

```bash
python grants.py track 123456 --status watching --priority high
python grants.py track 123456 --status preparing --notes "Contacted program officer 3/17"
python grants.py track 123456 --status applied
```

Status options: `watching`, `preparing`, `applied`, `won`, `lost`, `expired`

---

### `stats`
Summary statistics across your database.

```bash
python grants.py stats
```

Shows: total grants found, qualified count, high-score count, tracked count, upcoming deadlines.

---

### `export`
Export qualified grants to CSV or JSON.

```bash
python grants.py export --format csv --output qualified_grants.csv
python grants.py export --format json --min-score 60 --output grants.json
python grants.py export --format csv  # prints to stdout
```

---

## How Scoring Works

Each grant is scored across three dimensions:

### Fit Score (40% of overall)
"Do we actually qualify for this?"
- **Eligibility type**: Is the grant open to small businesses / for-profit entities? Nonprofits-only or government-only = disqualified (score = 0)
- **Geographic match**: California or national scope = qualifies; other single-state = disqualified
- **Keyword overlap**: How much does the grant description align with our industry keywords?

### Value Score (30% of overall)
"Is this worth pursuing?"
- **Award size**: Log-scale scoring ($50K → ~57pts, $1M → ~76pts, $25M → ~95pts)
- **Funding instrument**: Grant (100) > Cooperative Agreement (80) > Contract (60) > Other (40)
- **Status**: Posted (100) > Forecasted (70)

### Ease Score (30% of overall)
"How hard is the application?"
- **Deadline**: >90 days (100) → 60-90 (80) → 30-60 (60) → 14-30 (40) → <14 (20) → past (0)
- **Attachment count**: 0-3 docs (100) → 4-6 (70) → 7-10 (50) → 10+ (30)
- **Complexity signals**: Penalizes cost-share requirements, prior-award requirements; bonuses for standard forms and SBIR Phase I

**Any grant with overall score < 50 or qualified=0 is hidden from default output.** Use `--min-score 0` to see everything in the database.

---

## Pre-loaded Search Profiles

Two profiles come pre-seeded:

**`broadband`** — broadband infrastructure operator
- Keywords: broadband, fixed wireless, rural connectivity, last mile, digital equity, ...
- Agencies: USDA, FCC, DOC-NTIA, DOC-EDA, SBA
- Geographic focus: California
- Min award: $25,000

**`automation`** — AI/automation consultancy
- Keywords: artificial intelligence, SBIR, STTR, automation, machine learning, ...
- Agencies: SBA, NSF, DOE, DOC-NIST, DOD
- Geographic focus: United States
- Min award: $10,000

---

## Adding Custom Search Profiles

Profiles are stored in the SQLite database (`data/grants.db`). You can add them directly:

```python
from database.engine import get_engine, get_session, init_db
from database.models import SearchProfile
from database.seed import seed
import json
from datetime import datetime, timezone
from ulid import ULID

engine = get_engine()
init_db(engine)
Session = get_session(engine)

with Session() as session:
    profile = SearchProfile(
        id=str(ULID()),
        name="myprofile",
        keywords=json.dumps(["solar energy", "clean energy", "renewable"]),
        agencies=json.dumps(["DOE", "EPA"]),
        eligibility_types=json.dumps(["small business", "for-profit"]),
        min_award=50000,
        geographic_focus="California",
        industry="energy",
        is_active=1,
        created_at=datetime.now(timezone.utc).isoformat(),
        updated_at=datetime.now(timezone.utc).isoformat(),
    )
    session.add(profile)
    session.commit()
```

Then use it: `python grants.py scan --profile myprofile`

---

## Project Structure

```
grant-opportunity-ranker/
├── grants.py              # Main CLI (click)
├── api/
│   ├── grants_gov.py      # Grants.gov API client (search + detail)
│   └── sam_gov.py         # SAM.gov stub (needs API key)
├── scoring/
│   ├── fit.py             # Eligibility/geo/keyword scoring
│   ├── value.py           # Award size/instrument/status scoring
│   ├── ease.py            # Deadline/complexity scoring
│   └── composite.py       # Weighted composite
├── database/
│   ├── engine.py          # SQLAlchemy setup
│   ├── models.py          # ORM models
│   └── seed.py            # Default profile seeding
├── data/                  # Runtime data (gitignored)
│   └── grants.db          # SQLite database
├── tests/                 # pytest test suite
└── requirements.txt
```

---

## Running Tests

```bash
python -m pytest tests/ -v
```
