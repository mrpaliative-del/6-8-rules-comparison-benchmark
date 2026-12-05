import csv
import hashlib
import io
import os
import sys
from datetime import datetime, timezone
from typing import Any, List, Optional
import requests
from app.scanner import FinishedMatchRecord, MatchStorage

DEFAULT_FEED_URLS = [
    "https://raw.githubusercontent.com/openfootball/football.json/master/2026-27/en.1.json",
    "https://raw.githubusercontent.com/openfootball/football.json/master/2026-27/es.1.json",
    "https://raw.githubusercontent.com/openfootball/football.json/master/2026-27/it.1.json",
    "https://raw.githubusercontent.com/openfootball/football.json/master/2026-27/de.1.json",
    "https://raw.githubusercontent.com/openfootball/football.json/master/2026-27/fr.1.json",
    "https://www.football-data.co.uk/mmz4281/2627/E0.csv",
    "https://www.football-data.co.uk/mmz4281/2627/SP1.csv",
    "https://www.football-data.co.uk/mmz4281/2627/I1.csv",
    "https://www.football-data.co.uk/mmz4281/2627/D1.csv",
    "https://www.football-data.co.uk/mmz4281/2627/F1.csv",
    "https://www.football-data.co.uk/mmz4281/2627/N1.csv",
]


def _parse_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    s = str(val).strip()
    if s == "" or s.lower() in {"na", "nan", "none", "null", "-"}:
        return None
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return None


def _normalize_date(raw_date: Any, fallback: str) -> str:
    if not raw_date:
        return fallback
    s = str(raw_date).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s[:10]


def _stable_match_id(prefix: str, league: str, m_date: str, home: str, away: str, idx: int) -> str:
    raw_key = f"{prefix}|{league}|{m_date}|{home}|{away}|{idx}"
    digest = hashlib.sha1(raw_key.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{digest}"


def _parse_csv_records(url: str, text: str) -> List[FinishedMatchRecord]:
    records: List[FinishedMatchRecord] = []
    reader = csv.DictReader(io.StringIO(text))
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    for idx, row in enumerate(reader):
        home = (row.get("HomeTeam") or row.get("home_team") or row.get("home") or "").strip()
        away = (row.get("AwayTeam") or row.get("away_team") or row.get("away") or "").strip()
        hg = _parse_int(row.get("FTHG") if row.get("FTHG") is not None else row.get("home_goals"))
        ag = _parse_int(row.get("FTAG") if row.get("FTAG") is not None else row.get("away_goals"))

        if not home or not away or hg is None or ag is None:
            continue

        hs = _parse_int(row.get("HS") if row.get("HS") is not None else row.get("home_shots"))
        aws = _parse_int(row.get("AS") if row.get("AS") is not None else row.get("away_shots"))
        league = (row.get("Div") or row.get("league") or url.split("/")[-1]).strip()
        m_date = _normalize_date(row.get("Date") or row.get("date"), today)

        records.append(
            FinishedMatchRecord(
                match_id=_stable_match_id("csv", league, m_date, home, away, idx),
                match_date=m_date,
                league=league,
                home_team=home,
                away_team=away,
                home_goals=hg,
                away_goals=ag,
                home_shots=hs,
                away_shots=aws,
            )
        )
    return records


def _parse_json_records(url: str, payload: Any) -> List[FinishedMatchRecord]:
    records: List[FinishedMatchRecord] = []
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if isinstance(payload, dict):
        league = str(payload.get("name") or payload.get("league") or url.split("/")[-1]).strip()
        items = payload.get("matches") or payload.get("data") or []
    elif isinstance(payload, list):
        league = url.split("/")[-1]
        items = payload
    else:
        return records

    for idx, m in enumerate(items):
        if not isinstance(m, dict):
            continue
        home = str(m.get("team1") or m.get("home_team") or m.get("home") or "").strip()
        away = str(m.get("team2") or m.get("away_team") or m.get("away") or "").strip()

        score = m.get("score") or {}
        ft = score.get("ft") if isinstance(score, dict) else None
        if isinstance(ft, (list, tuple)) and len(ft) >= 2:
            hg = _parse_int(ft[0])
            ag = _parse_int(ft[1])
        else:
            hg = _parse_int(m.get("home_goals"))
            ag = _parse_int(m.get("away_goals"))

        if not home or not away or hg is None or ag is None:
            continue

        hs = _parse_int(m.get("home_shots"))
        aws = _parse_int(m.get("away_shots"))
        m_date = _normalize_date(m.get("date") or m.get("match_date"), today)

        records.append(
            FinishedMatchRecord(
                match_id=_stable_match_id("json", league, m_date, home, away, idx),
                match_date=m_date,
                league=league,
                home_team=home,
                away_team=away,
                home_goals=hg,
                away_goals=ag,
                home_shots=hs,
                away_shots=aws,
            )
        )
    return records


def fetch_url_feed(url: str) -> List[FinishedMatchRecord]:
    resp = requests.get(url, timeout=25)
    resp.raise_for_status()
    content_type = (resp.headers.get("Content-Type") or "").lower()

    if url.lower().endswith(".json") or "application/json" in content_type:
        return _parse_json_records(url, resp.json())
    return _parse_csv_records(url, resp.text)


def sync_url_feeds(urls: Optional[List[str]] = None) -> int:
    raw_env = os.getenv("FEED_URLS", "")
    env_list = [u.strip() for u in raw_env.replace("\n", ",").split(",") if u.strip()]
    feed_list = urls or (env_list if env_list else DEFAULT_FEED_URLS)

    all_records: List[FinishedMatchRecord] = []
    for url in feed_list:
        try:
            recs = fetch_url_feed(url)
            print(f"Fetched {len(recs)} finished matches from {url}")
            all_records.extend(recs)
        except Exception as exc:
            print(f"Warning: failed to fetch {url}: {exc}")

    store = MatchStorage()
    try:
        total = store.upsert_matches(all_records)
        print(f"Total records upserted across {len(feed_list)} URLs: {total}")
        return total
    finally:
        store.close()


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "sync"
    if mode == "sync":
        sync_url_feeds()
