"""Agent run lifecycle: a small state machine persisted in the runs table.

The shared gateway is asynchronous (create job, poll), so a run advances one
step per /advance request from the browser. All state lives in Postgres, which
keeps it correct across serverless instances.

Engines
- "shared-model": extraction + query planning by the model (call 1), tools run
  by the agent loop, selection + explanations by the model (call 2).
- "byok": the visitor's own Anthropic key, native tool-use loop (model calls
  search_projects / get_project itself).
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
GATEWAY_RUNS_PER_10_MIN = 6
RUNS_PER_10_MIN = 40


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
              simulate_timeout: bool, retry_of: int | None, byok_key: str | None,
              gateway_create: Callable[[str, str], str] | None = None,
              byok_runner: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    if db.recent_runs(conn, ws, 10) >= RUNS_PER_10_MIN:
        raise PermissionError("Too many runs from this demo session in 10 minutes. Wait a little and try again.")

    if simulate_timeout:
        run = db.insert_run(conn, ws, brief, engine="shared-model", simulate_timeout=True, retry_of=retry_of)
        trace = [{"kind": "llm", "name": "extract_requirements", "by": "model",
                  "args": {"brief": brief["external_id"]}, "result": "waiting for the AI service..."}]
        return db.update_run(conn, run["id"], state={"phase": "simulated", "deadline": _now() + SIMULATED_TIMEOUT_S},
                             trace=trace, engine_note="Timeout simulation is on for this run.")

    if byok_key:
        run = db.insert_run(conn, ws, brief, engine="byok", simulate_timeout=False, retry_of=retry_of)
        runner = byok_runner or llm.run_byok_agent
        try:
            out = runner(byok_key, brief, projects)
        except TimeoutError as e:
            return _fail(conn, run, f"AI service timed out: {e}", [])
        except llm.BadModelOutput as e:
            return finish_with_rules(conn, run, brief, projects, f"Your model's answer was rejected ({e}); rules engine result shown.")
        except Exception as e:  # provider errors (bad key, quota) -> labelled fallback, the key is never echoed
            return finish_with_rules(conn, run, brief, projects, f"Your Anthropic key call failed ({type(e).__name__}); rules engine result shown.")
        reqs = out["requirements"] or rules.extract_requirements(brief)
        matches = llm.decorate_matches(out["selection"]["matches"], projects, reqs)
        result = {"requirements": reqs, "matches": matches,
                  "no_match_reason": None if matches else (out["selection"]["no_match_reason"] or "No relevant past project."),
                  "questions": out["open_questions"] or rules.open_questions(brief)}
        return _finish(conn, run, brief, result, out["trace"], note=f"Your own Anthropic key, model {llm.BYOK_MODEL}, native tool use.")

    base = gateway_base()
    use_model = engine_pref == "auto" and base is not None
    run = db.insert_run(conn, ws, brief, engine="shared-model" if use_model else "rules", simulate_timeout=False, retry_of=retry_of)
    if not use_model:
        note = "Rules engine selected." if engine_pref == "rules" else "Shared model is not configured on this deploy; rules engine used."
        return finish_with_rules(conn, run, brief, projects, note)
    if db.recent_runs(conn, ws, 10, engine="shared-model") > GATEWAY_RUNS_PER_10_MIN:
        return finish_with_rules(conn, run, brief, projects, "Shared-model quota for this session is used up for now; rules engine used.")
    create = gateway_create or llm.gateway_create
    try:
        job = create(base, llm.extraction_prompt(brief))
    except llm.GatewayBusy as e:
        return finish_with_rules(conn, run, brief, projects, f"Shared model is busy ({e}); rules engine used.")
    trace = [{"kind": "llm", "name": "extract_requirements", "by": "model", "args": {"brief": brief["external_id"]},
              "result": "waiting for the model..."}]
    return db.update_run(conn, run["id"], state={"phase": "extract", "job": job, "since": _now()}, trace=trace,
                         engine_note="Shared model (no key needed).")


def advance_run(conn, run: dict[str, Any], brief: dict[str, Any], projects: list[dict[str, Any]], *,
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


def iso(dt: Any) -> Any:
    return dt.astimezone(timezone.utc).isoformat() if isinstance(dt, datetime) else dt
