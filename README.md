
# SolveEase 6-Rule Football Scanner — eight-rule engine

Standalone Python 3.10+ application. It does not depend on an earlier football scanner.

## What it does

- Imports Flashscore-style JSON or CSV match records.
- Stores match identity, competition, season, kickoff, status, scores, team IDs, total shots and source provenance in SQLite.
- Filters upcoming fixtures with the six mandatory core rules and two conditional shot-conversion rules.
- Exposes a small dashboard and JSON API.
- Keeps provider integrations independent and labels source availability honestly.

**This is an analysis/filtering tool only. It does not place bets or claim that a PASS is a probability or guarantee.**

## Rule contract

Rules 1–6 use each team's last five completed matches overall (home and away combined), newest first:

1. Home team's points percentage >= 60.0%.
2. Away team's points percentage <= 40.0%.
3. Home team's goals scored average >= 2.40.
4. Away team's goals scored average <= 1.70.
5. Home team's goals conceded average <= 0.90.
6. Away team's goals conceded average >= 1.50.

Rules 7–8 use venue-specific histories:

7. Home team's last five home matches: at least three valid `home_shots > 0`; conversion = goals scored in those valid matches / total shots in those valid matches * 100; must be >= 22%.
8. Away team's last five away matches: at least three valid `away_shots > 0`; conversion = goals scored in those valid matches / total shots in those valid matches * 100; must be <= 10%.

For Rules 7–8, the implementation uses the valid shot-count matches within the last five venue-specific matches. It sums goals and shots over the same valid subset. If fewer than three valid matches exist, that rule is REVIEW.

Overall status:
- REJECT if any rule fails.
- REVIEW if no rule fails but core history is insufficient or a conditional shot rule cannot be evaluated.
- PASS only when all eight rules pass.

A core history must contain exactly five valid, distinct, completed matches for each team. Scheduled, live, postponed, abandoned, invalid-score and undated rows are not counted.

## Flashscore-style ingestion

Flashscore does not offer a documented public developer API. This project does **not** scrape Flashscore pages, reverse engineer private endpoints, bypass access controls or claim a direct Flashscore connection. Import an export or dataset you are authorized to use.

### JSON

The importer accepts a JSON array, a single match object, or an object containing `matches`, `results`, `data` or `items`.

Example:

```json
{
  "matches": [{
    "matchId": "abc123",
    "sport": "football",
    "country": "England",
    "competition": "Premier League",
    "season": "2026/27",
    "round": "Round 1",
    "startTime": "2026-08-01T15:00:00Z",
    "status": "finished",
    "homeTeam": "Team A",
    "awayTeam": "Team B",
    "homeTeamId": "team-a",
    "awayTeamId": "team-b",
    "homeScore": 2,
    "awayScore": 1,
    "statistics": {
      "total_shots": {"home": 14, "away": 8}
    },
    "source": "flashscore",
    "sourceUrl": "https://www.flashscore.com/"
  }]
}
```

Also supported:
- `home_team` / `away_team`
- `homeScore` / `awayScore`, `home_goals` / `away_goals`
- `homeShots` / `awayShots`, `home_shots` / `away_shots`
- `score: {"home": 2, "away": 1}`
- `statistics` as a dictionary or list with a `Total Shots` statistic
- `startTime`, `start_time`, `kickoff_at`, `date`, or `datetime`
- Status variants such as `FT`, `finished`, `scheduled`, `live`, `postponed`

Dates should be ISO 8601. A timestamp with timezone is normalized to UTC. A timestamp without timezone is retained as timezone-unspecified; provide timezone-aware values for reliable ordering across regions.

### CSV

Use the headers in `samples/flashscore_matches.csv`. CamelCase and snake_case aliases are accepted. CSV shot columns: `homeShots`, `awayShots`.

## Run locally

Python 3.10 or newer:

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open `http://127.0.0.1:8000`. API docs: `/docs`. Health: `/health`.

## Render deployment

This repository includes `render.yaml`. Connect the GitHub repository to Render and deploy as a Web Service. The included free plan uses `/tmp` storage, which is ephemeral and may be cleared on restart/redeploy. For persistent history, attach a persistent disk if your Render plan supports it and set `DATABASE_PATH` to its mount path. Do not assume free instances provide persistent disks or always-on execution.

## API

- `GET /health`
- `GET /api/providers`
- `POST /api/ingest/flashscore` — multipart file field `file`, JSON or CSV
- `POST /api/ingest/{provider}` — provider in `football_data`, `espn`, `fbref`, `understat`, `clubelo`
- `GET /api/matches?status=finished&limit=200`
- `GET /api/scan`
- `GET /api/match/{match_id}/evaluate`

Provider adapters currently share a normalized file-import path. They are not live network connectors. Understat and ClubElo are enrichment sources only; neither changes the eight filter thresholds. A source is not considered live simply because its name appears in the registry.

## Validation and source reconciliation

- Match ID is the primary upsert key; absent IDs receive a deterministic fallback based on timestamp, teams and competition.
- Each input row is validated for teams, timestamp and non-negative score/statistics.
- Conflicting provider records with different match IDs are not automatically merged. Normalize team names and reconcile competing records before relying on them.
- The database stores the source and raw input JSON for auditability.
- This starter release does not claim cross-provider reconciliation or automated source-health verification. Review provenance before using results.
- Import enough completed historical matches for both teams and venue-specific shot histories before scanning fixtures.

## Tests

```bash
python -m unittest discover -s tests -v
```

## Important limitations

- No direct Flashscore API integration.
- No automatic Football-Data, ESPN, FBref, Understat or ClubElo fetcher in this release.
- No betting probability, odds model, bankroll logic or bet execution.
- The test/sample data is illustrative and must never be treated as real match evidence.
