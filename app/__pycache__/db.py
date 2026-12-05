
import sqlite3
from contextlib import contextmanager
from .config import DATABASE_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    match_id TEXT PRIMARY KEY,
    sport TEXT NOT NULL DEFAULT 'football',
    country TEXT,
    competition TEXT,
    season TEXT,
    round_name TEXT,
    kickoff_at TEXT NOT NULL,
    status TEXT NOT NULL,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    home_team_id TEXT,
    away_team_id TEXT,
    home_goals INTEGER,
    away_goals INTEGER,
    home_shots REAL,
    away_shots REAL,
    source TEXT NOT NULL,
    source_url TEXT,
    scraped_at TEXT,
    raw_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_matches_date ON matches(kickoff_at);
CREATE INDEX IF NOT EXISTS idx_matches_home ON matches(home_team, status, kickoff_at);
CREATE INDEX IF NOT EXISTS idx_matches_away ON matches(away_team, status, kickoff_at);
CREATE TABLE IF NOT EXISTS ingestion_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    received INTEGER NOT NULL,
    inserted_or_updated INTEGER NOT NULL,
    rejected INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    details_json TEXT NOT NULL
);
"""

@contextmanager
def connection():
    conn = sqlite3.connect(DATABASE_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    with connection() as conn:
        conn.executescript(SCHEMA)
