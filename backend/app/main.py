"""FastAPI backend for the brief-triage demo."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Literal

from fastapi import FastAPI, File, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from . import db, importer, llm, reviews, rules, runs, security

@asynccontextmanager
async def lifespan(_app: FastAPI):
    security.secret()  # fail fast on a missing / placeholder signing secret
    yield


app = FastAPI(title="Brief triage demo API", version="1.0", docs_url="/api/docs", openapi_url="/api/openapi.json",
              lifespan=lifespan)

WORKSPACES_PER_IP_HOUR = 60
WORKSPACES_GLOBAL_DAY = 2000
RESETS_PER_WS_10_MIN = 10

COOKIE = "bt_ws"


def _jsonable(v: Any) -> Any:
    if isinstance(v, datetime):
        return runs.iso(v)
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    return v


def _set_cookie(response: Response, ws: str) -> None:
    response.set_cookie(COOKIE, security.session_token(ws), httponly=True, samesite="lax", path="/",
                        secure=security.cookie_secure(), max_age=60 * 60 * 24 * 7)


def _ip(request: Request) -> str:
    return security.client_ip(request.headers, request.client.host if request.client else None)


def _workspace(request: Request) -> str:
    ws = security.verify_session(request.cookies.get(COOKIE))
    if not ws:
        raise HTTPException(401, "No demo session. Reload the page to start one.")
    return ws


def _import_records(conn, ws: str, rows: list[dict[str, Any]], source: str) -> dict[str, Any]:
    results, counts = [], {"created": 0, "updated": 0, "unchanged": 0, "rejected": 0}
    for i, raw in enumerate(rows):
        rec, err = importer.clean_record(raw)
        if err:
            counts["rejected"] += 1
            results.append({"row": i + 1, "external_id": str((raw or {}).get("external_id", ""))[:40] if isinstance(raw, dict) else "",
                            "outcome": "rejected", "error": err})
            continue
        if db.get_brief(conn, ws, rec["external_id"]) is None and db.count_briefs(conn, ws) >= importer.MAX_ROWS:
            counts["rejected"] += 1
            results.append({"row": i + 1, "external_id": rec["external_id"], "outcome": "rejected",
                            "error": f"demo sandbox holds at most {importer.MAX_ROWS} briefs"})
            continue
        r = db.upsert_brief(conn, ws, rec, source)
        counts[r["outcome"]] += 1
        results.append({"row": i + 1, **r})
    return {"source": source, **counts, "results": results}


def _seed_workspace(conn, ws: str) -> None:
    rows = importer.parse_csv((db.DATA_DIR / "sample_briefs_v1.csv").read_text())
    _import_records(conn, ws, rows, "sample CSV v1 (first visit)")


# --------------------------------------------------------------------------- session

@app.get("/api/session")
def session(request: Request, response: Response) -> dict[str, Any]:
    ws = security.verify_session(request.cookies.get(COOKIE))
    with db.connect() as conn, conn.transaction():
        if not ws or not db.workspace_exists(conn, ws):
            ip = _ip(request)
            db.quota_lock(conn, "quota:workspace")
            if (db.count_usage(conn, "workspace", 60, ip=ip) >= WORKSPACES_PER_IP_HOUR
                    or db.count_usage(conn, "workspace", 60 * 24) >= WORKSPACES_GLOBAL_DAY):
                raise HTTPException(429, "Too many new demo sessions from this network. Try again later.")
            db.record_usage(conn, "workspace", None, ip)
            ws = security.new_workspace()
            db.purge_old_workspaces(conn)
            db.ensure_workspace(conn, ws)
            _seed_workspace(conn, ws)
        _set_cookie(response, ws)
        return {"workspace": ws[:8], "import_key": security.import_key(ws), "brief_count": db.count_briefs(conn, ws),
                "shared_model": runs.gateway_base() is not None}


@app.post("/api/reset")
def reset(request: Request) -> dict[str, Any]:
    ws = _workspace(request)
    with db.connect() as conn, conn.transaction():
        db.quota_lock(conn, f"quota:reset:{ws}")
        if db.count_usage(conn, "reset", 10, ws=ws) >= RESETS_PER_WS_10_MIN:
            raise HTTPException(429, "Too many resets. Try again in a few minutes.")
        db.record_usage(conn, "reset", ws, _ip(request))
        db.reset_workspace(conn, ws)
        _seed_workspace(conn, ws)
        return {"ok": True}


# --------------------------------------------------------------------------- import

class BriefIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    external_id: str
    title: str = ""
    client_label: str = ""
    received_at: str = ""
    budget: str = ""
    deadline: str = ""
    description: str = ""


class BriefBatch(BaseModel):
    briefs: list[BriefIn] = Field(max_length=importer.MAX_ROWS)


@app.post("/api/briefs")
def api_import(payload: BriefIn | BriefBatch, request: Request,
               x_import_key: str | None = Header(default=None)) -> dict[str, Any]:
    """REST import. Upserts by external_id: re-sending a brief updates it instead of duplicating it."""
    ws = security.verify_import_key(x_import_key) if x_import_key else security.verify_session(request.cookies.get(COOKIE))
    if not ws:
        raise HTTPException(401, "Send your demo import key in the X-Import-Key header (shown on the REST API tab).")
    rows = [b.model_dump() for b in payload.briefs] if isinstance(payload, BriefBatch) else [payload.model_dump()]
    with db.connect() as conn, conn.transaction():
        if not db.workspace_exists(conn, ws):
            raise HTTPException(401, "This demo session has expired. Reload the demo for a new import key.")
        return _import_records(conn, ws, rows, "REST API")


@app.post("/api/import/csv")
async def csv_import(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    ws = _workspace(request)
    raw = await file.read(importer.MAX_CSV_BYTES + 1)
    try:
        rows = importer.parse_csv(raw.decode("utf-8", errors="replace"))
    except importer.ImportError_ as e:
        raise HTTPException(400, str(e)) from e
    with db.connect() as conn, conn.transaction():
        return _import_records(conn, ws, rows, f"CSV upload ({(file.filename or 'file.csv')[:60]})")


@app.post("/api/import/sample")
def sample_import(request: Request, variant: Literal["v1", "v2"] = "v1") -> dict[str, Any]:
    ws = _workspace(request)
    rows = importer.parse_csv((db.DATA_DIR / f"sample_briefs_{variant}.csv").read_text())
    with db.connect() as conn, conn.transaction():
        return _import_records(conn, ws, rows, f"sample CSV {variant}")


@app.get("/api/sample.csv")
def sample_csv(variant: Literal["v1", "v2"] = "v1") -> PlainTextResponse:
    return PlainTextResponse((db.DATA_DIR / f"sample_briefs_{variant}.csv").read_text(), media_type="text/csv",
                             headers={"content-disposition": f'attachment; filename="sample_briefs_{variant}.csv"'})


# --------------------------------------------------------------------------- briefs + review

@app.get("/api/briefs")
def list_briefs(request: Request) -> list[dict[str, Any]]:
    ws = _workspace(request)
    with db.connect() as conn:
        return _jsonable(db.list_briefs(conn, ws))


def _brief_payload(conn, brief: dict[str, Any]) -> dict[str, Any]:
    b = {k: brief[k] for k in ("external_id", "title", "client_label", "received_at", "budget", "deadline",
                                "description", "revision", "created_at", "updated_at")}
    return _jsonable({"brief": b, "review": db.get_review(conn, brief["id"]),
                      "imports": db.brief_imports(conn, brief["id"]), "runs": db.runs_for_brief(conn, brief["id"])})


@app.get("/api/briefs/{external_id}")
def get_brief(external_id: str, request: Request) -> dict[str, Any]:
    ws = _workspace(request)
    with db.connect() as conn:
        brief = db.get_brief(conn, ws, external_id)
        if not brief:
            raise HTTPException(404, "Brief not found")
        return _brief_payload(conn, brief)


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["undecided", "follow_up", "pass"]
    questions: list[dict[str, Any]] = Field(max_length=reviews.MAX_QUESTIONS)
    note: str = Field(default="", max_length=1000)


@app.put("/api/briefs/{external_id}/review")
def save_review(external_id: str, body: ReviewIn, request: Request) -> dict[str, Any]:
    ws = _workspace(request)
    with db.connect() as conn, conn.transaction():
        brief = db.get_brief(conn, ws, external_id)
        if not brief:
            raise HTTPException(404, "Brief not found")
        db.get_review(conn, brief["id"], lock=True)
        db.save_review(conn, brief["id"], body.decision, reviews.clean_questions(body.questions), body.note.strip())
        return _jsonable(db.get_review(conn, brief["id"]))


# --------------------------------------------------------------------------- runs

class RunIn(BaseModel):
    # extra="forbid": the browser cannot smuggle prompt text into a run
    model_config = ConfigDict(extra="forbid")
    engine: Literal["auto", "rules"] = "auto"
    simulate_timeout: bool = False
    retry_of: int | None = None


@app.post("/api/briefs/{external_id}/runs")
def start_run(external_id: str, body: RunIn, request: Request,
              x_model_key: str | None = Header(default=None), x_anthropic_key: str | None = Header(default=None),
              x_model_id: str | None = Header(default=None)) -> dict[str, Any]:
    ws = _workspace(request)
    key = (x_model_key or x_anthropic_key or "").strip() or None  # X-Anthropic-Key: older clients
    provider, model = "anthropic", None
    if key:
        provider = llm.detect_provider(key)
        if provider is None:
            raise HTTPException(400, "That does not look like an Anthropic (sk-ant-...) or OpenAI (sk-...) API key.")
        try:
            model = llm.resolve_model(provider, x_model_id)
        except ValueError:
            raise HTTPException(400, "Model id may only contain letters, digits, '.', '_', ':' and '-' (max 64).") from None
    with db.connect() as conn:
        with conn.transaction():
            brief = db.get_brief(conn, ws, external_id, lock=True)
            if not brief:
                raise HTTPException(404, "Brief not found")
            projects = db.list_projects(conn)
            try:
                run = runs.start_run(conn, ws, brief, projects, engine_pref=body.engine, simulate_timeout=body.simulate_timeout,
                                     retry_of=body.retry_of, byok=bool(key) and not body.simulate_timeout, ip=_ip(request),
                                     byok_provider=provider, byok_model=model)
            except runs.QuotaExceeded as e:
                raise HTTPException(429, str(e)) from e
        if run["status"] == "running" and (run["state"] or {}).get("phase") == "byok":
            # Committed above; the model loop runs with no transaction or row lock held.
            try:
                outcome = runs.execute_byok(key, brief, projects, provider=provider, model=model)
            finally:
                db.release_byok_lease(run["state"]["lease"])
            with conn.transaction():
                current = db.get_run(conn, ws, run["id"], lock=True) or db.get_run(conn, ws, run["id"])
                if current is None:  # the sandbox was reset while the model was working
                    raise HTTPException(409, "This brief was reset while the agent was running. Run it again.")
                run = runs.complete_byok(conn, current, brief, projects, outcome)
        return _jsonable(run)


@app.post("/api/runs/{run_id}/advance")
def advance(run_id: int, request: Request) -> dict[str, Any]:
    ws = _workspace(request)
    with db.connect() as conn, conn.transaction():
        run = db.get_run(conn, ws, run_id, lock=True)
        if run is None:
            run = db.get_run(conn, ws, run_id)  # locked by a concurrent advance, or not ours
            if run is None:
                raise HTTPException(404, "Run not found")
            return _jsonable(run)
        brief = conn.execute("select * from briefs where id=%s", (run["brief_id"],)).fetchone()
        return _jsonable(runs.advance_run(conn, run, dict(brief), db.list_projects(conn), ip=_ip(request)))


# --------------------------------------------------------------------------- library

@app.get("/api/projects")
def projects() -> list[dict[str, Any]]:
    with db.connect() as conn:
        return db.list_projects(conn)


@app.get("/api/projects/{project_id}")
def project(project_id: str) -> dict[str, Any]:
    with db.connect() as conn:
        p = rules.get_project(db.list_projects(conn), project_id)
    if not p:
        raise HTTPException(404, "Project not found")
    return p


@app.get("/api/health")
def health() -> dict[str, Any]:
    with db.connect() as conn:
        n = conn.execute("select count(*) as n from projects").fetchone()["n"]
    return {"ok": True, "projects": n}


@app.exception_handler(security.ConfigError)
def config_error(_req: Request, exc: security.ConfigError) -> JSONResponse:
    return JSONResponse({"detail": "Server is not configured: " + str(exc)}, status_code=503)


@app.exception_handler(RuntimeError)
def runtime_error(_req: Request, exc: RuntimeError) -> JSONResponse:
    return JSONResponse({"detail": "Server is not configured: " + str(exc)}, status_code=503)


# Docker / single-process deployment: serve the built React app from the same server.
# (On Vercel the static files are served by the platform and this is not set.)
if os.environ.get("STATIC_DIR"):
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=os.environ["STATIC_DIR"], html=True), name="static")
