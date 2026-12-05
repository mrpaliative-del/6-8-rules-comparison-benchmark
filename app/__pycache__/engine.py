
from collections import defaultdict
from datetime import datetime, timezone
from .db import connection

def _dt(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None

def _valid_completed(row):
    if row["status"] != "finished":
        return False
    if row["home_goals"] is None or row["away_goals"] is None:
        return False
    if row["home_goals"] < 0 or row["away_goals"] < 0:
        return False
    return _dt(row["kickoff_at"]) is not None

def _team_history(rows, team, venue=None):
    selected = []
    for r in rows:
        if venue == "home" and r["home_team"].casefold() != team.casefold():
            continue
        if venue == "away" and r["away_team"].casefold() != team.casefold():
            continue
        if venue is None and team.casefold() not in (r["home_team"].casefold(), r["away_team"].casefold()):
            continue
        if not _valid_completed(r):
            continue
        if r["home_team"].casefold() == team.casefold():
            gf, ga, shots = r["home_goals"], r["away_goals"], r["home_shots"]
        else:
            gf, ga, shots = r["away_goals"], r["home_goals"], r["away_shots"]
        if gf > ga:
            points = 3
        elif gf == ga:
            points = 1
        else:
            points = 0
        selected.append({
            "match_id": r["match_id"], "date": r["kickoff_at"], "opponent":
                r["away_team"] if r["home_team"].casefold() == team.casefold() else r["home_team"],
            "venue": "home" if r["home_team"].casefold() == team.casefold() else "away",
            "goals_for": gf, "goals_against": ga, "shots": shots, "points": points
        })
    selected.sort(key=lambda x: (_dt(x["date"]) or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)
    # Duplicate match rows cannot count twice for a team.
    deduped, seen = [], set()
    for item in selected:
        if item["match_id"] not in seen:
            seen.add(item["match_id"])
            deduped.append(item)
    return deduped[:5]

def _rule(rule_id, name, value, operator, threshold, status, detail):
    return {"rule": rule_id, "name": name, "value": value, "operator": operator,
            "threshold": threshold, "status": status, "detail": detail}

def evaluate_fixture(fixture, all_rows):
    home, away = fixture["home_team"], fixture["away_team"]
    h5 = _team_history(all_rows, home)
    a5 = _team_history(all_rows, away)
    rules = []
    if len(h5) < 5 or len(a5) < 5:
        missing = []
        if len(h5) < 5: missing.append(f"{home}: {len(h5)}/5 overall completed matches")
        if len(a5) < 5: missing.append(f"{away}: {len(a5)}/5 overall completed matches")
        return {
            "match_id": fixture["match_id"], "home_team": home, "away_team": away,
            "kickoff_at": fixture["kickoff_at"], "status": "REVIEW",
            "rules": [], "reason": "Insufficient core history: " + "; ".join(missing),
            "history": {"home_overall": h5, "away_overall": a5}
        }
    def aggregate(hist):
        return {
            "form": sum(x["points"] for x in hist) / 15 * 100,
            "scored": sum(x["goals_for"] for x in hist) / 5,
            "conceded": sum(x["goals_against"] for x in hist) / 5
        }
    hm, am = aggregate(h5), aggregate(a5)
    core = [
        ("1","home_form_pct",hm["form"],">=",60.0),
        ("2","away_form_pct",am["form"],"<=",40.0),
        ("3","home_scored",hm["scored"],">=",2.40),
        ("4","away_scored",am["scored"],"<=",1.70),
        ("5","home_conceded",hm["conceded"],"<=",0.90),
        ("6","away_conceded",am["conceded"],">=",1.50),
    ]
    for rid, name, value, op, threshold in core:
        passed = value >= threshold if op == ">=" else value <= threshold
        rules.append(_rule(rid,name,round(value,4),op,threshold,"PASS" if passed else "FAIL",
                           f"Calculated from exactly five overall completed matches."))
    home_home5 = _team_history(all_rows, home, "home")
    away_away5 = _team_history(all_rows, away, "away")
    def conversion(hist):
        usable = [x for x in hist if x["shots"] is not None and x["shots"] > 0]
        if len(usable) < 3:
            return None, len(usable), sum(x["shots"] or 0 for x in usable), sum(x["goals_for"] for x in usable)
        shots = sum(x["shots"] for x in usable)
        goals = sum(x["goals_for"] for x in usable)
        return (goals / shots * 100 if shots else None), len(usable), shots, goals
    hconv, hcount, hshots, hgoals = conversion(home_home5)
    aconv, acount, ashots, agoals = conversion(away_away5)
    rules.append(_rule("7","home_conv_pct",round(hconv,4) if hconv is not None else None,">=",22.0,
                       "PASS" if hconv is not None and hconv >= 22 else "FAIL" if hconv is not None else "REVIEW",
                       f"{hcount} valid home-shot matches in last five home matches; {hgoals} goals / {hshots} shots."))
    rules.append(_rule("8","away_conv_pct",round(aconv,4) if aconv is not None else None,"<=",10.0,
                       "PASS" if aconv is not None and aconv <= 10 else "FAIL" if aconv is not None else "REVIEW",
                       f"{acount} valid away-shot matches in last five away matches; {agoals} goals / {ashots} shots."))
    statuses = [r["status"] for r in rules]
    overall = "REJECT" if "FAIL" in statuses else "REVIEW" if "REVIEW" in statuses else "PASS"
    return {
        "match_id": fixture["match_id"], "home_team": home, "away_team": away,
        "kickoff_at": fixture["kickoff_at"], "status": overall, "rules": rules,
        "reason": "All eight rules passed." if overall == "PASS" else
                  "At least one rule failed." if overall == "REJECT" else
                  "Conditional shot data is insufficient for a complete decision.",
        "history": {"home_overall": h5, "away_overall": a5,
                    "home_last5_home": home_home5, "away_last5_away": away_away5}
    }

def scan_upcoming():
    with connection() as conn:
        rows = conn.execute("SELECT * FROM matches").fetchall()
    upcoming = [r for r in rows if r["status"] in {"scheduled", "not started"}]
    results = [evaluate_fixture(f, rows) for f in upcoming]
    results.sort(key=lambda x: x["kickoff_at"])
    return results
