
import csv
import io
import json
import re
from datetime import datetime, timezone
from typing import Any

FINISHED = {"finished", "ft", "full time", "after penalties", "after extra time", "ended", "complete", "completed"}
STATUS_MAP = {
    "finished": "finished", "ft": "finished", "full time": "finished",
    "completed": "finished", "complete": "finished", "ended": "finished",
    "scheduled": "scheduled", "not started": "scheduled", "ns": "scheduled",
    "live": "live", "in progress": "live", "postponed": "postponed",
    "cancelled": "cancelled", "canceled": "cancelled", "abandoned": "abandoned",
    "interrupted": "interrupted", "after penalties": "finished",
    "after extra time": "finished", "aet": "finished"
}

def first(d: dict, *keys):
    for key in keys:
        if key in d and d[key] not in (None, ""):
            return d[key]
    return None

def as_int(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Boolean is not a score")
    n = int(float(value))
    if n < 0:
        raise ValueError("Negative score/shots are invalid")
    return n

def as_float(value):
    if value is None or value == "":
        return None
    n = float(value)
    if n < 0:
        raise ValueError("Negative statistics are invalid")
    return n

def normalize_status(value):
    raw = str(value or "").strip().lower()
    return STATUS_MAP.get(raw, raw or "unknown")

def extract_shots(record: dict):
    home = first(record, "home_shots", "homeShots", "homeTotalShots")
    away = first(record, "away_shots", "awayShots", "awayTotalShots")
    stats = record.get("statistics") or record.get("stats")
    if isinstance(stats, dict):
        home = home if home is not None else first(stats, "home_shots", "homeShots", "home_total_shots", "homeTotalShots")
        away = away if away is not None else first(stats, "away_shots", "awayShots", "away_total_shots", "awayTotalShots")
        # Some exports nest statistics by label.
        for key, val in stats.items():
            label = re.sub(r"[^a-z]", "", str(key).lower())
            if "totalshots" in label or label == "shots":
                if isinstance(val, dict):
                    home = home if home is not None else first(val, "home", "homeValue", "home_value")
                    away = away if away is not None else first(val, "away", "awayValue", "away_value")
    elif isinstance(stats, list):
        for item in stats:
            if not isinstance(item, dict):
                continue
            label = re.sub(r"[^a-z]", "", str(first(item, "name", "label", "type", "key") or "").lower())
            if label in {"totalshots", "shots", "totalshot"}:
                home = home if home is not None else first(item, "home", "homeValue", "home_value", "homeTeam")
                away = away if away is not None else first(item, "away", "awayValue", "away_value", "awayTeam")
    return as_float(home), as_float(away)

def normalize_match(item: dict, default_source="flashscore"):
    if not isinstance(item, dict):
        raise ValueError("Each match must be a JSON object")
    match_id = first(item, "matchId", "match_id", "id", "eventId")
    home = first(item, "homeTeam", "home_team", "home", "participantHome")
    away = first(item, "awayTeam", "away_team", "away", "participantAway")
    if isinstance(home, dict):
        home_id = first(home, "id", "teamId", "team_id")
        home_name = first(home, "name", "title", "team")
    else:
        home_id, home_name = first(item, "homeTeamId", "home_team_id"), home
    if isinstance(away, dict):
        away_id = first(away, "id", "teamId", "team_id")
        away_name = first(away, "name", "title", "team")
    else:
        away_id, away_name = first(item, "awayTeamId", "away_team_id"), away
    if not match_id:
        # Deterministic fallback for files without upstream match IDs.
        basis = "|".join(str(x or "") for x in (
            first(item, "startTime", "start_time", "kickoff_at", "date"),
            home_name, away_name, first(item, "competition", "league")
        ))
        match_id = "derived-" + __import__("hashlib").sha256(basis.encode()).hexdigest()[:20]
    if not home_name or not away_name:
        raise ValueError("Missing homeTeam or awayTeam")
    kickoff = first(item, "startTime", "start_time", "kickoff_at", "date", "datetime")
    if not kickoff:
        raise ValueError("Missing startTime/kickoff_at")
    kickoff = str(kickoff).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(kickoff)
        if parsed.tzinfo is None:
            # Preserve local/unspecified timestamp explicitly rather than silently assigning UTC.
            kickoff = parsed.isoformat()
        else:
            kickoff = parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        raise ValueError(f"Invalid ISO date/time: {kickoff}")
    status = normalize_status(first(item, "status", "matchStatus", "state"))
    hg = first(item, "homeScore", "home_score", "homeGoals", "home_goals")
    ag = first(item, "awayScore", "away_score", "awayGoals", "away_goals")
    score = item.get("score")
    if isinstance(score, dict):
        hg = hg if hg is not None else first(score, "home", "homeScore")
        ag = ag if ag is not None else first(score, "away", "awayScore")
    hs, aws = extract_shots(item)
    source = str(first(item, "source") or default_source)
    return {
        "match_id": str(match_id), "sport": str(first(item, "sport") or "football").lower(),
        "country": first(item, "country"), "competition": first(item, "competition", "league", "tournament"),
        "season": first(item, "season"), "round_name": first(item, "round", "roundName", "stage"),
        "kickoff_at": kickoff, "status": status, "home_team": str(home_name).strip(),
        "away_team": str(away_name).strip(), "home_team_id": str(home_id) if home_id else None,
        "away_team_id": str(away_id) if away_id else None,
        "home_goals": as_int(hg), "away_goals": as_int(ag),
        "home_shots": hs, "away_shots": aws, "source": source,
        "source_url": first(item, "sourceUrl", "source_url", "url"),
        "scraped_at": first(item, "scrapedAt", "scraped_at"),
        "raw_json": json.dumps(item, ensure_ascii=False, sort_keys=True),
    }

def parse_payload(payload: bytes, filename: str, source="flashscore"):
    text = payload.decode("utf-8-sig")
    if filename.lower().endswith(".csv"):
        rows = list(csv.DictReader(io.StringIO(text)))
    else:
        data = json.loads(text)
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict):
            rows = data.get("matches") or data.get("results") or data.get("data") or data.get("items")
            if isinstance(rows, dict):
                rows = rows.get("matches") or rows.get("results") or []
            if rows is None:
                # One-match object
                rows = [data] if any(k in data for k in ("matchId", "match_id", "homeTeam", "home_team")) else []
        else:
            raise ValueError("JSON root must be an object or array")
    normalized, errors = [], []
    for index, row in enumerate(rows):
        try:
            normalized.append(normalize_match(row, source))
        except Exception as exc:
            errors.append({"row": index + 1, "error": str(exc)})
    return normalized, errors

def store_matches(matches):
    from .db import connection
    now = datetime.now(timezone.utc).isoformat()
    count = 0
    with connection() as conn:
        for m in matches:
            conn.execute("""
            INSERT INTO matches (
              match_id,sport,country,competition,season,round_name,kickoff_at,status,
              home_team,away_team,home_team_id,away_team_id,home_goals,away_goals,
              home_shots,away_shots,source,source_url,scraped_at,raw_json,updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(match_id) DO UPDATE SET
              sport=excluded.sport,country=excluded.country,competition=excluded.competition,
              season=excluded.season,round_name=excluded.round_name,kickoff_at=excluded.kickoff_at,
              status=excluded.status,home_team=excluded.home_team,away_team=excluded.away_team,
              home_team_id=excluded.home_team_id,away_team_id=excluded.away_team_id,
              home_goals=excluded.home_goals,away_goals=excluded.away_goals,
              home_shots=excluded.home_shots,away_shots=excluded.away_shots,
              source=excluded.source,source_url=excluded.source_url,scraped_at=excluded.scraped_at,
              raw_json=excluded.raw_json,updated_at=excluded.updated_at
            """, (
                m["match_id"],m["sport"],m["country"],m["competition"],m["season"],m["round_name"],
                m["kickoff_at"],m["status"],m["home_team"],m["away_team"],m["home_team_id"],
                m["away_team_id"],m["home_goals"],m["away_goals"],m["home_shots"],m["away_shots"],
                m["source"],m["source_url"],m["scraped_at"],m["raw_json"],now
            ))
            count += 1
    return count
