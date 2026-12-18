"""Agent run lifecycle: a small state machine persisted in the runs table.

The shared gateway is asynchronous (create job, poll), so a run advances one
step per /advance request from the browser. All state lives in Postgres, which
keeps it correct across serverless instances.

Engines
- "shared-model": extraction + query planning by the model (call 1), tools run
  by the agent loop, selection + explanations by the model (call 2).
- "byok": the visitor's own Anthropic or OpenAI key, native tool-use loop (model
  calls search_projects / get_project itself).
- "rules": deterministic fallback, always labelled as such in the UI.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any, Callable

from . import db, llm, reviews, rules

SIMULATED_TIMEOUT_S = 4
STEP_TIMEOUT_S = 100
BYOK_DEADLINE_S = 50

# Quotas, counted from the append-only usage_events table (see db.py).
RUNS_PER_WS_10_MIN = 40
MODEL_CALLS_PER_WS_10_MIN = 8      # one gateway job = one call; a full model run is two calls
MODEL_CALLS_PER_IP_10_MIN = 12
MODEL_CALLS_GLOBAL_10_MIN = 40
BYOK_CONCURRENT_GLOBAL = 4
BYOK_CONCURRENT_PER_WS = 1


class QuotaExceeded(Exception):
    pass


def model_call_allowed(ws: str, ip: str) -> bool:
    return db.reserve("model_call", ws, ip, [
        (MODEL_CALLS_PER_WS_10_MIN, {"ws": ws}),
        (MODEL_CALLS_PER_IP_10_MIN, {"ip": ip}),
        (MODEL_CALLS_GLOBAL_10_MIN, {}),
    ])


def gateway_base() -> str | None:
    return os.environ.get("DEMO_LLM_URL") or None


def _now() -> float:
    return time.time()


def _finish(conn, run: dict[str, Any], brief: dict[str, Any], result: dict[str, Any], trace: list[dict[str, Any]],
            engine: str | None = None, note: str | None = None) -> dict[str, Any]:
    review = db.get_review(conn, brief["id"], lock=True)
    merged = reviews.merge_questions(review["questions"], result.get("questions", []))
    db.save_review(conn, brief["id"], review["decision"], merged, review["note"])
    fields: dict[str, Any] = {"status": "done", "result": result, "trace": trace, "state": {}}
    if engine:
        fields["engine"] = engine
    if note is not None:
        fields["engine_note"] = note
    return db.update_run(conn, run["id"], **fields)


def _fail(conn, run: dict[str, Any], message: str, trace: list[dict[str, Any]]) -> dict[str, Any]:
    trace = trace + [{"kind": "error", "name": "run failed", "by": "agent loop", "args": {}, "result": message}]
    return db.update_run(conn, run["id"], status="failed", error=message, trace=trace, state={})


def _rules_result(brief, projects) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    r = rules.run_rules_agent(brief, projects)
    trace = r.pop("trace")
    return r, trace


def finish_with_rules(conn, run, brief, projects, note: str, prior_trace: list | None = None) -> dict[str, Any]:
    result, trace = _rules_result(brief, projects)
    return _finish(conn, run, brief, result, (prior_trace or []) + trace, engine="rules", note=note)


def start_run(conn, ws: str, brief: dict[str, Any], projects: list[dict[str, Any]], *, engine_pref: str,
              simulate_timeout: bool, retry_of: int | None, byok: bool = False, ip: str = "unknown",
              byok_provider: str = "anthropic", byok_model: str | None = None,
              gateway_create: Callable[[str, str], str] | None = None) -> dict[str, Any]:
    """Creates the run. A BYOK run is only inserted here (phase 'byok'); the caller commits, runs the model
    outside any transaction (execute_byok) and stores the outcome in a new transaction (complete_byok)."""
    conn.execute("set local lock_timeout = '5s'")
    db.quota_lock(conn, f"quota:run:{ws}")
    if db.count_usage(conn, "run", 10, ws=ws) >= RUNS_PER_WS_10_MIN:
        raise QuotaExceeded("Too many runs from this demo session in 10 minutes. Wait a little and try again.")
    db.record_usage(conn, "run", ws, ip)

    if simulate_timeout:
        run = db.insert_run(conn, ws, brief, engine="shared-model", simulate_timeout=True, retry_of=retry_of)
        trace = [{"kind": "llm", "name": "extract_requirements", "by": "model",
                  "args": {"brief": brief["external_id"]}, "result": "waiting for the AI service..."}]
        return db.update_run(conn, run["id"], state={"phase": "simulated", "deadline": _now() + SIMULATED_TIMEOUT_S},
                             trace=trace, engine_note="Timeout simulation is on for this run.")

    if byok:
        db.quota_lock(conn, "quota:byok")
        if db.active_byok_leases(conn) >= BYOK_CONCURRENT_GLOBAL or db.active_byok_leases(conn, ws) >= BYOK_CONCURRENT_PER_WS:
            raise QuotaExceeded("Too many runs with a personal key are in progress. Try again in a minute.")
        db.record_usage(conn, "byok_run", ws, ip)
        run = db.insert_run(conn, ws, brief, engine="byok", simulate_timeout=False, retry_of=retry_of)
        lease = db.add_byok_lease(conn, ws, run["id"], BYOK_DEADLINE_S + 30)
        model = byok_model or llm.resolve_model(byok_provider)
        label = llm.BYOK_PROVIDER_LABELS[byok_provider]
        return db.update_run(conn, run["id"], state={"phase": "byok", "since": _now(), "lease": lease,
                                                     "provider": byok_provider, "model": model},
                             engine_note=f"Your own {label} key, model {model}, native tool use.")

    base = gateway_base()
    use_model = engine_pref == "auto" and base is not None
    run = db.insert_run(conn, ws, brief, engine="shared-model" if use_model else "rules", simulate_timeout=False, retry_of=retry_of)
    if not use_model:
        note = "Rules engine selected." if engine_pref == "rules" else "Shared model is not configured on this deploy; rules engine used."
        return finish_with_rules(conn, run, brief, projects, note)
    if not model_call_allowed(ws, ip):
        return finish_with_rules(conn, run, brief, projects, "Shared-model quota is used up for now; rules engine used.")
    create = gateway_create or llm.gateway_create
    try:
        job = create(base, llm.extraction_prompt(brief))
    except llm.GatewayBusy as e:
        return finish_with_rules(conn, run, brief, projects, f"Shared model is busy ({e}); rules engine used.")
    trace = [{"kind": "llm", "name": "extract_requirements", "by": "model", "args": {"brief": brief["external_id"]},
              "result": "waiting for the model..."}]
    return db.update_run(conn, run["id"], state={"phase": "extract", "job": job, "since": _now()}, trace=trace,
                         engine_note="Shared model (no key needed).")


def execute_byok(key: str, brief: dict[str, Any], projects: list[dict[str, Any]],
                 runner: Callable[..., dict[str, Any]] | None = None, provider: str = "anthropic",
                 model: str | None = None) -> tuple[str, Any]:
    """Runs the model loop. Must be called OUTSIDE a database transaction. Never raises; never echoes the key."""
    try:
        return "ok", (runner or llm.run_byok_agent)(key, brief, projects, deadline_s=BYOK_DEADLINE_S,
                                                     provider=provider, model=model)
    except TimeoutError as e:
        return "timeout", str(e)
    except llm.BadModelOutput as e:
        return "bad", str(e)
    except Exception as e:  # provider errors (bad key, quota)
        return "error", type(e).__name__


def complete_byok(conn, run: dict[str, Any], brief: dict[str, Any], projects: list[dict[str, Any]],
                  outcome: tuple[str, Any]) -> dict[str, Any]:
    if run["status"] != "running":
        return run
    kind, out = outcome
    if kind == "timeout":
        return _fail(conn, run, f"AI service timed out: {out}. Retry the run; your edits are kept.", [])
    if kind == "bad":
        return finish_with_rules(conn, run, brief, projects, f"Your model's answer was rejected ({out}); rules engine result shown.")
    if kind == "error":
        label = llm.BYOK_PROVIDER_LABELS.get((run.get("state") or {}).get("provider", ""), "model provider")
        return finish_with_rules(conn, run, brief, projects, f"Your {label} key call failed ({out}); rules engine result shown.")
    reqs = out["requirements"] or rules.extract_requirements(brief)
    matches = llm.decorate_matches(out["selection"]["matches"], projects, reqs)
    result = {"requirements": reqs, "matches": matches,
              "no_match_reason": None if matches else (out["selection"]["no_match_reason"] or "No relevant past project."),
              "questions": out["open_questions"] or rules.open_questions(brief)}
    return _finish(conn, run, brief, result, out["trace"])


def advance_run(conn, run: dict[str, Any], brief: dict[str, Any], projects: list[dict[str, Any]], *, ip: str = "unknown",
                gateway_poll: Callable[[str, str], tuple[str, str | None]] | None = None,
                gateway_create: Callable[[str, str], str] | None = None, now: float | None = None) -> dict[str, Any]:
    if run["status"] != "running":
        return run
    now = _now() if now is None else now
    st = run["state"] or {}
    trace = list(run["trace"] or [])
    phase = st.get("phase")

    if phase == "simulated":
        if now < st["deadline"]:
            return run
        trace[-1] = {**trace[-1], "result": f"no response within {SIMULATED_TIMEOUT_S} s"}
        return _fail(conn, run, f"AI service timed out after {SIMULATED_TIMEOUT_S} s (simulated). "
                                "Nothing was lost: retry the run, your questions and decision stay as they are.", trace)

    if phase == "byok":  # finished by the request that started it; only a crashed request leaves it here
        if now - st["since"] > BYOK_DEADLINE_S + 30:
            return _fail(conn, run, "AI service timed out (no result from the model call). Retry the run; your edits are kept.", trace)
        return run

    base = gateway_base()
    if not base:
        return finish_with_rules(conn, run, brief, projects, "Shared model went offline mid-run; rules engine used.", trace)
    poll = gateway_poll or llm.gateway_poll
    status, text = poll(base, st["job"])
    if status == "running":
        if now - st["since"] > STEP_TIMEOUT_S:
            trace[-1] = {**trace[-1], "result": f"no response within {STEP_TIMEOUT_S} s"}
            return _fail(conn, run, f"AI service timed out after {STEP_TIMEOUT_S} s. Retry the run; your edits are kept.", trace)
        return run
    if status == "error":
        return finish_with_rules(conn, run, brief, projects, f"Shared model failed ({text}); rules engine used.", trace)

    if phase == "extract":
        try:
            ext = llm.parse_extraction(text or "")
        except llm.BadModelOutput as e:
            trace[-1] = {**trace[-1], "result": f"rejected: {e}"}
            return finish_with_rules(conn, run, brief, projects, f"Model output rejected ({e}); rules engine used.", trace)
        trace[-1] = {**trace[-1], "result": f"{len(ext['requirements'])} requirement(s), {len(ext['search_queries'])} search query(ies) planned"}
        queries = ext["search_queries"] or rules.plan_queries(brief, ext["requirements"])
        candidates, tool_trace = llm.run_tools(projects, queries, by="model (planned queries)")
        trace += tool_trace
        if not candidates:
            result = {"requirements": ext["requirements"], "matches": [],
                      "no_match_reason": "No relevant past project: none of the searches returned a project above the relevance threshold.",
                      "questions": ext["open_questions"] or rules.open_questions(brief)}
            return _finish(conn, run, brief, result, trace)
        if not model_call_allowed(run_ws(run), ip):
            return finish_with_rules(conn, run, brief, projects, "Shared-model quota used up at the matching step; rules engine used.", trace)
        create = gateway_create or llm.gateway_create
        try:
            job = create(base, llm.selection_prompt(brief, ext["requirements"], candidates))
        except llm.GatewayBusy as e:
            return finish_with_rules(conn, run, brief, projects, f"Shared model busy at the matching step ({e}); rules engine used.", trace)
        trace.append({"kind": "llm", "name": "select_matches", "by": "model",
                      "args": {"candidates": [c["id"] for c in candidates]}, "result": "waiting for the model..."})
        return db.update_run(conn, run["id"], trace=trace,
                             state={"phase": "select", "job": job, "since": now, "requirements": ext["requirements"],
                                    "questions": ext["open_questions"], "candidates": [c["id"] for c in candidates]})

    if phase == "select":
        try:
            sel = llm.parse_selection(text or "", set(st["candidates"]))
        except llm.BadModelOutput as e:
            trace[-1] = {**trace[-1], "result": f"rejected: {e}"}
            return finish_with_rules(conn, run, brief, projects, f"Model output rejected ({e}); rules engine used.", trace)
        trace[-1] = {**trace[-1], "result": f"{len(sel['matches'])} match(es)" + ("" if sel["matches"] else " - no relevant project")}
        matches = llm.decorate_matches(sel["matches"], projects, st["requirements"])
        result = {"requirements": st["requirements"], "matches": matches,
                  "no_match_reason": None if matches else sel["no_match_reason"],
                  "questions": sel["open_questions"] or st.get("questions") or rules.open_questions(brief)}
        return _finish(conn, run, brief, result, trace)

    return _fail(conn, run, "Unknown run state.", trace)


def run_ws(run: dict[str, Any]) -> str:
    return str(run["workspace_id"])


def iso(dt: Any) -> Any:
    return dt.astimezone(timezone.utc).isoformat() if isinstance(dt, datetime) else dt
