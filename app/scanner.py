import os
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple


@dataclass(frozen=True)
class ScannerConfig:
    min_home_form_pct: float = 60.0
    max_away_form_pct: float = 40.0
    min_home_scored: float = 2.40
    max_away_scored: float = 1.70
    max_home_conceded: float = 0.90
    min_away_conceded: float = 1.50
    min_home_conv_pct: float = 22.0
    max_away_conv_pct: float = 10.0
    rolling_window: int = 5
    min_shot_games: int = 3
    max_active_rules: int = 8


@dataclass
class FinishedMatchRecord:
    match_id: str
    match_date: str  # YYYY-MM-DD
    league: str
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int
    home_shots: Optional[int] = None
    away_shots: Optional[int] = None


@dataclass
class ParsedFlashscoreFixture:
    league: str
    kickoff: str
    home_team: str
    away_team: str
    odds_1x2: List[str] = field(default_factory=list)
    is_postponed_or_live: bool = False


TEAM_ALIASES: Dict[str, str] = {
    "paris sg": "paris saint germain",
    "paris saint germain fc": "paris saint germain",
    "psg": "paris saint germain",
    "nottm forest": "nottingham forest",
    "nottingham": "nottingham forest",
    "nottingham forest fc": "nottingham forest",
    "ein frankfurt": "eintracht frankfurt",
    "man city": "manchester city",
    "manchester city fc": "manchester city",
    "man utd": "manchester united",
    "manchester united fc": "manchester united",
    "spurs": "tottenham hotspur",
    "b monchengladbach": "borussia monchengladbach",
    "fc koln": "fc koln",
    "inter": "inter milan",
    "internazionale": "inter milan",
    "psv": "psv eindhoven",
    "az alkmaar": "az",
    "dep a coruna": "deportivo la coruna",
}


def norm_team(name: str) -> str:
    no_country = re.sub(r"\([a-zA-Z]{2,4}\)", "", name)
    cleaned = re.sub(r"[^a-z0-9\s]", " ", no_country.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return TEAM_ALIASES.get(cleaned, cleaned)


def parse_flashscore_text(raw_text: str) -> List[ParsedFlashscoreFixture]:
    current_league = "UNKNOWN"
    fixtures: List[ParsedFlashscoreFixture] = []

    noise_prefixes = (
        "m.flashscore",
        "football |",
        "today |",
        "all games |",
        "refresh now",
        "football »",
        "advertisement",
        "bet on ",
        "odds provided",
        "top",
        "gamble responsibly",
        "copyright",
    )

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith(noise_prefixes):
            continue

        if (" Standings" in line) or (
            ":" in line and " - " not in line and not re.match(r"^\d{2}:\d{2}", line)
        ):
            current_league = line.replace(" Standings", "").strip()
            continue

        m = re.match(
            r"^(?P<prefix>\d{2}:\d{2}|Postponed|Cancelled|Finished|\d+'|HT|FT)?\s*"
            r"(?P<home>.+?)\s+-\s+(?P<away>.+?)"
            r"(?:\s+(?P<score>\d+\s*-\s*\d+(?:\s*\([^)]+\))?|-))?"
            r"(?:\s*\[\s*(?P<odds>[^\]]+)\s*\])?$",
            line,
        )
        if not m:
            continue

        prefix = (m.group("prefix") or "").strip()
        home = m.group("home").strip()
        away = m.group("away").strip()
        score = (m.group("score") or "").strip()
        odds_raw = (m.group("odds") or "").strip()

        if not home or not away or len(home) > 50 or len(away) > 50:
            continue

        odds_list = [o.strip() for o in odds_raw.split("|")] if odds_raw else []
        skip_status = prefix in {"Postponed", "Cancelled", "Finished", "HT", "FT"} or prefix.endswith("'")
        has_finished_score = bool(re.match(r"^\d+\s*-\s*\d+", score))

        fixtures.append(
            ParsedFlashscoreFixture(
                league=current_league,
                kickoff=prefix or "--:--",
                home_team=home,
                away_team=away,
                odds_1x2=odds_list,
                is_postponed_or_live=(skip_status or has_finished_score),
            )
        )

    return fixtures


class MatchStorage:
    def __init__(self, db_url: Optional[str] = None) -> None:
        self.db_url = db_url or os.getenv("DATABASE_URL", "sqlite:///scanner_cache.sqlite")
        self.is_pg = self.db_url.startswith(("postgres://", "postgresql://"))
        if self.is_pg:
            import psycopg

            self.conn = psycopg.connect(self.db_url)
        else:
            path = self.db_url.replace("sqlite:///", "", 1)
            self.conn = sqlite3.connect(path)
        self._init_schema()

    def _init_schema(self) -> None:
        sql = """
        CREATE TABLE IF NOT EXISTS finished_matches (
            match_id TEXT PRIMARY KEY,
            match_date TEXT NOT NULL,
            league TEXT NOT NULL,
            home_key TEXT NOT NULL,
            away_key TEXT NOT NULL,
            home_goals INTEGER NOT NULL,
            away_goals INTEGER NOT NULL,
            home_shots INTEGER,
            away_shots INTEGER
        )
        """
        cur = self.conn.cursor()
        cur.execute(sql)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_matches_date ON finished_matches(match_date)")
        self.conn.commit()

    def upsert_matches(self, records: Iterable[FinishedMatchRecord]) -> int:
        rows = [
            (
                r.match_id,
                r.match_date,
                r.league,
                norm_team(r.home_team),
                norm_team(r.away_team),
                int(r.home_goals),
                int(r.away_goals),
                int(r.home_shots) if r.home_shots is not None else None,
                int(r.away_shots) if r.away_shots is not None else None,
            )
            for r in records
        ]
        if not rows:
            return 0

        ph = "%s" if self.is_pg else "?"
        placeholders = ", ".join([ph] * 9)
        query = f"""
        INSERT INTO finished_matches (
            match_id, match_date, league, home_key, away_key,
            home_goals, away_goals, home_shots, away_shots
        ) VALUES ({placeholders})
        ON CONFLICT(match_id) DO UPDATE SET
            match_date=EXCLUDED.match_date,
            league=EXCLUDED.league,
            home_goals=EXCLUDED.home_goals,
            away_goals=EXCLUDED.away_goals,
            home_shots=COALESCE(EXCLUDED.home_shots, finished_matches.home_shots),
            away_shots=COALESCE(EXCLUDED.away_shots, finished_matches.away_shots)
        """
        cur = self.conn.cursor()
        cur.executemany(query, rows)
        self.conn.commit()
        return len(rows)

    def load_history(self, before_date: str) -> Dict[str, List[Tuple[str, float, int, int, Optional[int]]]]:
        ph = "%s" if self.is_pg else "?"
        cur = self.conn.cursor()
        cur.execute(
            f"""
            SELECT match_date, home_key, away_key, home_goals, away_goals, home_shots, away_shots
            FROM finished_matches
            WHERE match_date < {ph}
            ORDER BY match_date ASC, match_id ASC
            """,
            (before_date,),
        )
        history: Dict[str, List[Tuple[str, float, int, int, Optional[int]]]] = {}
        for m_date, h_key, a_key, hg, ag, hs, aws in cur.fetchall():
            if hg > ag:
                h_pts, a_pts = 3.0, 0.0
            elif hg < ag:
                h_pts, a_pts = 0.0, 3.0
            else:
                h_pts, a_pts = 1.0, 1.0
            history.setdefault(h_key, []).append((m_date, h_pts, hg, ag, hs))
            history.setdefault(a_key, []).append((m_date, a_pts, ag, hg, aws))
        return history

    def close(self) -> None:
        self.conn.close()


def _rolling_metrics(
    games: List[Tuple[str, float, int, int, Optional[int]]],
    window: int = 5,
    min_shot_games: int = 3,
) -> Dict[str, Optional[float]]:
    if len(games) < window:
        return {"form_pct": None, "scored": None, "conceded": None, "conv_pct": None}

    recent = games[-window:]
    form_pct = round((sum(g[1] for g in recent) / (window * 3.0)) * 100.0, 2)
    scored = round(sum(g[2] for g in recent) / float(window), 2)
    conceded = round(sum(g[3] for g in recent) / float(window), 2)

    shot_rows = [(g[2], g[4]) for g in recent if g[4] is not None and g[4] > 0]
    total_shots = sum(s for _, s in shot_rows)
    if len(shot_rows) >= min_shot_games and total_shots > 0:
        conv_pct: Optional[float] = round((sum(gf for gf, _ in shot_rows) / total_shots) * 100.0, 2)
    else:
        conv_pct = None

    return {"form_pct": form_pct, "scored": scored, "conceded": conceded, "conv_pct": conv_pct}


def scan_flashscore_slate(
    raw_text: str,
    storage: MatchStorage,
    scan_date: Optional[str] = None,
    cfg: ScannerConfig = ScannerConfig(),
) -> Dict[str, Any]:
    cutoff = scan_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    parsed = parse_flashscore_text(raw_text)
    upcoming = [f for f in parsed if not f.is_postponed_or_live]
    history = storage.load_history(before_date=cutoff)

    passes: List[Dict[str, Any]] = []
    rejects: List[Dict[str, Any]] = []
    no_data: List[Dict[str, Any]] = []

    for fx in upcoming:
        h_stats = _rolling_metrics(history.get(norm_team(fx.home_team), []), cfg.rolling_window, cfg.min_shot_games)
        a_stats = _rolling_metrics(history.get(norm_team(fx.away_team), []), cfg.rolling_window, cfg.min_shot_games)

        metrics: Dict[str, Optional[float]] = {
            "home_form_pct": h_stats["form_pct"],
            "away_form_pct": a_stats["form_pct"],
            "home_scored": h_stats["scored"],
            "away_scored": a_stats["scored"],
            "home_conceded": h_stats["conceded"],
            "away_conceded": a_stats["conceded"],
            "home_conv_pct": h_stats["conv_pct"],
            "away_conv_pct": a_stats["conv_pct"],
        }

        core_keys = (
            "home_form_pct",
            "away_form_pct",
            "home_scored",
            "away_scored",
            "home_conceded",
            "away_conceded",
        )
        missing = [k for k in core_keys if metrics[k] is None]
        if missing:
            no_data.append(
                {
                    "league": fx.league,
                    "kickoff": fx.kickoff,
                    "fixture": f"{fx.home_team} - {fx.away_team}",
                    "odds": fx.odds_1x2,
                    "status": "NO_COMPARISON_DATA",
                    "rules_evaluated": 0,
                    "missing_core": missing,
                }
            )
            continue

        checks: List[Tuple[str, bool]] = [
            ("home_form_pct", metrics["home_form_pct"] >= cfg.min_home_form_pct),  # type: ignore[operator]
            ("away_form_pct", metrics["away_form_pct"] <= cfg.max_away_form_pct),  # type: ignore[operator]
            ("home_scored", metrics["home_scored"] >= cfg.min_home_scored),        # type: ignore[operator]
            ("away_scored", metrics["away_scored"] <= cfg.max_away_scored),        # type: ignore[operator]
            ("home_conceded", metrics["home_conceded"] <= cfg.max_home_conceded),  # type: ignore[operator]
            ("away_conceded", metrics["away_conceded"] >= cfg.min_away_conceded),  # type: ignore[operator]
        ]
        if cfg.max_active_rules >= 7 and metrics["home_conv_pct"] is not None:
            checks.append(("home_conv_pct", metrics["home_conv_pct"] >= cfg.min_home_conv_pct))  # type: ignore[operator]
        if cfg.max_active_rules >= 8 and metrics["away_conv_pct"] is not None:
            checks.append(("away_conv_pct", metrics["away_conv_pct"] <= cfg.max_away_conv_pct))  # type: ignore[operator]

        failed = [name for name, ok in checks if not ok]
        item = {
            "league": fx.league,
            "kickoff": fx.kickoff,
            "fixture": f"{fx.home_team} - {fx.away_team}",
            "odds": fx.odds_1x2,
            "status": "VERIFIED_PASS" if not failed else "VERIFIED_REJECT",
            "rules_evaluated": len(checks),
            "metrics": metrics,
            "failed_rules": failed,
        }
        if not failed:
            passes.append(item)
        else:
            rejects.append(item)

    return {
        "scan_date": cutoff,
        "summary": {
            "parsed_total": len(parsed),
            "upcoming_checked": len(upcoming),
            "verified_pass": len(passes),
            "verified_reject": len(rejects),
            "no_comparison_data": len(no_data),
        },
        "passes": passes,
        "rejects": rejects,
        "no_data": no_data,
    }
