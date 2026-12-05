from pathlib import Path
from typing import Optional
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from app.scanner import MatchStorage, scan_flashscore_slate

app = FastAPI(title="Flashscore 6-8 Rule Scanner")
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))


class ScanRequest(BaseModel):
    raw_text: str
    scan_date: Optional[str] = None


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"request": request},
    )


@app.post("/api/scan")
def api_scan(req: ScanRequest):
    store = MatchStorage()
    try:
        return scan_flashscore_slate(req.raw_text, store, scan_date=req.scan_date)
    finally:
        store.close()
