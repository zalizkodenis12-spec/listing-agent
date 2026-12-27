from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from agent.pipeline import generate_kyero_xml, is_excluded, publish_single_portal
from database import get_conn, init_db

init_db()

app = FastAPI(title="VerdeList AI Backend", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

ROOT_DIR = Path(__file__).resolve().parent.parent


class RunRequest(BaseModel):
    property: dict[str, Any]
    portal_ids: list[str]
    force_retry: bool = False


@app.get("/health")
def health():
    return {"ok": True, "service": "verdelist-ai"}


@app.get("/")
def serve_index():
    idx = ROOT_DIR / "index.html"
    if idx.is_file():
        return FileResponse(idx, media_type="text/html")
    return {"ok": True}


@app.post("/api/runs")
async def run_publications(req: RunRequest):
    results = []
    for pid in req.portal_ids:
        if is_excluded(pid):
            raise HTTPException(status_code=400, detail="Idealista and Fotocasa are excluded")
        res = await publish_single_portal(req.property, pid, force_retry=req.force_retry)
        results.append(res)
    return {"ok": True, "count": len(results), "results": results}


@app.get("/api/publications")
def list_publications():
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM publications ORDER BY updated_ts DESC").fetchall()]
    return {"ok": True, "publications": rows}


@app.post("/api/export/kyero.xml")
def export_kyero(prop: dict[str, Any]):
    xml_body = generate_kyero_xml(prop)
    return Response(content=xml_body, media_type="application/xml")
