
import json
from datetime import datetime, timezone
from fastapi import FastAPI, UploadFile, File, HTTPException, Query
from fastapi.responses import HTMLResponse
from .config import APP_NAME, VERSION
from .db import init_db, connection
from .ingest import parse_payload, store_matches
from .engine import scan_upcoming, evaluate_fixture
from .sources import PROVIDERS

app = FastAPI(title=APP_NAME, version=VERSION)

@app.on_event("startup")
def startup():
    init_db()

@app.get("/", response_class=HTMLResponse)
def dashboard():
    with connection() as conn:
        total = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
        finished = conn.execute("SELECT COUNT(*) FROM matches WHERE status='finished'").fetchone()[0]
        upcoming = conn.execute("SELECT COUNT(*) FROM matches WHERE status IN ('scheduled','not started')").fetchone()[0]
    return f"""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{APP_NAME}</title><style>
    body{{font:16px system-ui;max-width:980px;margin:24px auto;padding:0 16px;color:#18212b}}
    h1{{font-size:26px}} .grid{{display:flex;gap:12px;flex-wrap:wrap}} .card{{border:1px solid #ddd;border-radius:12px;padding:16px;min-width:130px}}
    button{{padding:12px 16px;border:0;border-radius:8px;background:#172b4d;color:white}}
    input{{margin:12px 0}} pre{{white-space:pre-wrap;background:#f5f6f8;padding:12px;border-radius:8px}}
    a{{color:#1357a6}} </style></head><body>
    <h1>{APP_NAME}</h1><p>Eight-rule fixture filter · Flashscore-style JSON/CSV ingestion · analysis only</p>
    <div class="grid"><div class="card"><b>{total}</b><br>Stored matches</div>
    <div class="card"><b>{finished}</b><br>Completed results</div><div class="card"><b>{upcoming}</b><br>Upcoming fixtures</div></div>
    <h2>Import match data</h2><p>Upload JSON or CSV. Recommended fields are documented in the README.</p>
    <form id="upload"><input type="file" name="file" accept=".json,.csv" required><button>Import file</button></form>
    <pre id="out">Ready.</pre>
    <h2>Scanner</h2><p><a href="/api/scan">View upcoming fixture scan (JSON)</a> · <a href="/docs">API documentation</a> · <a href="/api/providers">Provider status</a></p>
    <script>
    document.getElementById('upload').addEventListener('submit',async e=>{{e.preventDefault();let f=e.target.querySelector('input').files[0];let d=new FormData();d.append('file',f);
    let r=await fetch('/api/ingest/flashscore',{{method:'POST',body:d}});document.getElementById('out').textContent=JSON.stringify(await r.json(),null,2);}});
    </script></body></html>"""

@app.get("/health")
def health():
    return {"status":"ok","app":APP_NAME,"version":VERSION,"rules":8,"database":"connected"}

@app.get("/api/providers")
def providers():
    return {"providers": PROVIDERS, "checked_at": datetime.now(timezone.utc).isoformat()}

@app.post("/api/ingest/flashscore")
async def ingest_flashscore(file: UploadFile = File(...)):
    filename = file.filename or "upload.json"
    if not filename.lower().endswith((".json",".csv")):
        raise HTTPException(400,"Only JSON and CSV files are supported")
    payload = await file.read()
    if len(payload) > 20_000_000:
        raise HTTPException(413,"File exceeds 20 MB limit")
    try:
        matches, errors = parse_payload(payload, filename, "flashscore")
    except Exception as exc:
        raise HTTPException(400,f"Could not parse file: {exc}")
    saved = store_matches(matches)
    with connection() as conn:
        conn.execute("INSERT INTO ingestion_runs(source,received,inserted_or_updated,rejected,created_at,details_json) VALUES(?,?,?,?,?,?)",
          ("flashscore",len(matches)+len(errors),saved,len(errors),datetime.now(timezone.utc).isoformat(),json.dumps(errors)))
    return {"status":"complete" if not errors else "complete_with_row_errors",
            "source":"flashscore_import","received":len(matches)+len(errors),
            "stored_or_updated":saved,"rejected":len(errors),"errors":errors[:100]}

@app.post("/api/ingest/{provider}")
async def ingest_provider(provider: str, file: UploadFile = File(...)):
    if provider not in PROVIDERS:
        raise HTTPException(404,"Unknown provider")
    filename = file.filename or "upload.json"
    if not filename.lower().endswith((".json",".csv")):
        raise HTTPException(400,"Only JSON and CSV files are supported")
    payload = await file.read()
    if len(payload) > 20_000_000:
        raise HTTPException(413,"File exceeds 20 MB limit")
    try:
        matches, errors = parse_payload(payload, filename, provider)
    except Exception as exc:
        raise HTTPException(400,f"Could not parse file: {exc}")
    saved = store_matches(matches)
    return {"status":"complete" if not errors else "complete_with_row_errors",
            "provider":provider,"stored_or_updated":saved,"rejected":len(errors),"errors":errors[:100],
            "note":"Imported records are stored as source-tagged match records; conflicts must be checked before relying on a fixture."}

@app.get("/api/scan")
def scan():
    return {"status":"complete","rule_count":8,"results":scan_upcoming()}

@app.get("/api/matches")
def matches(status: str | None = Query(default=None), limit: int = Query(default=200, ge=1, le=2000)):
    sql = "SELECT match_id,competition,season,kickoff_at,status,home_team,away_team,home_goals,away_goals,home_shots,away_shots,source FROM matches"
    params = []
    if status:
        sql += " WHERE status=?"
        params.append(status.lower())
    sql += " ORDER BY kickoff_at DESC LIMIT ?"
    params.append(limit)
    with connection() as conn:
        rows = conn.execute(sql,params).fetchall()
    return {"count":len(rows),"matches":[dict(r) for r in rows]}

@app.get("/api/match/{match_id}/evaluate")
def evaluate(match_id: str):
    with connection() as conn:
        rows = conn.execute("SELECT * FROM matches").fetchall()
    fixture = next((r for r in rows if r["match_id"] == match_id),None)
    if fixture is None:
        raise HTTPException(404,"Match not found")
    return evaluate_fixture(fixture,rows)
