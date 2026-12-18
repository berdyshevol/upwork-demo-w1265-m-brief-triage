"""API contracts against a real PostgreSQL."""
import json

from app import llm, runs
from tests.test_llm import INJECTION


def _session(client):
    return client.get("/api/session").json()


def test_first_visit_seeds_six_sample_briefs(client):
    briefs = client.get("/api/briefs").json()
    assert [b["external_id"] for b in briefs] == [f"BR-100{i}" for i in range(1, 7)]


def test_reimporting_the_same_csv_creates_no_duplicates(client):
    r = client.post("/api/import/sample", params={"variant": "v1"}).json()
    assert (r["created"], r["updated"], r["unchanged"]) == (0, 0, 6)
    r = client.post("/api/import/sample", params={"variant": "v2"}).json()
    assert (r["created"], r["updated"], r["unchanged"]) == (1, 1, 5)
    assert {x["external_id"]: x["outcome"] for x in r["results"]}["BR-1001"] == "updated"
    briefs = client.get("/api/briefs").json()
    assert len(briefs) == 7
    assert next(b for b in briefs if b["external_id"] == "BR-1001")["revision"] == 2


def test_csv_upload_upserts_and_reports_rejected_rows(client):
    csv_text = ("external_id,title,description\n"
                "BR-1002,Dealer ordering portal v2,Changed description\n"
                "BR-2000,New one,Something new\n"
                ",missing id,desc\n")
    r = client.post("/api/import/csv", files={"file": ("x.csv", csv_text, "text/csv")}).json()
    assert (r["created"], r["updated"], r["rejected"]) == (1, 1, 1)


def test_rest_import_with_import_key_updates_by_external_id(client):
    key = _session(client)["import_key"]
    body = {"external_id": "BR-1003", "title": "Beehive scale firmware", "description": "Now also a dashboard."}
    other = client.__class__(client.app)  # a different caller: no cookie, only the key
    r = other.post("/api/briefs", json=body, headers={"X-Import-Key": key}).json()
    assert r["updated"] == 1 and r["results"][0]["revision"] == 2
    r = other.post("/api/briefs", json={"briefs": [body]}, headers={"X-Import-Key": key}).json()
    assert r["unchanged"] == 1
    assert len(client.get("/api/briefs").json()) == 6


def test_rest_import_rejects_bad_key(client):
    other = client.__class__(client.app)
    r = other.post("/api/briefs", json={"external_id": "X", "title": "t", "description": "d"},
                   headers={"X-Import-Key": "00000000-0000-4000-8000-000000000000.bad"})
    assert r.status_code == 401


def test_rules_run_finds_evidence_and_provider_question(client):
    run = client.post("/api/briefs/BR-1001/runs", json={"engine": "rules"}).json()
    assert run["status"] == "done" and run["engine"] == "rules"
    assert run["result"]["matches"][0]["project_id"] == "P-001"
    detail = client.get("/api/briefs/BR-1001").json()
    assert any("payment provider" in q["text"] for q in detail["review"]["questions"])


def test_no_match_brief(client):
    run = client.post("/api/briefs/BR-1003/runs", json={"engine": "rules"}).json()
    assert run["result"]["matches"] == [] and run["result"]["no_match_reason"].startswith("No relevant past project")


def test_timeout_then_retry_keeps_reviewer_edits(client, monkeypatch):
    client.post("/api/briefs/BR-1001/runs", json={"engine": "rules"})
    review = client.get("/api/briefs/BR-1001").json()["review"]
    qs = review["questions"]
    qs[0] = {**qs[0], "text": "Stripe or Mollie? (they mentioned SEPA on the call)", "edited": True}
    qs.append({"id": "mine", "text": "Who owns the member data today?", "origin": "reviewer"})
    client.put("/api/briefs/BR-1001/review", json={"decision": "follow_up", "questions": qs, "note": "promising"}).raise_for_status()

    failed = client.post("/api/briefs/BR-1001/runs", json={"simulate_timeout": True}).json()
    assert failed["status"] == "running"
    monkeypatch.setattr(runs, "_now", lambda: 10 ** 11)
    failed = client.post(f"/api/runs/{failed['id']}/advance").json()
    assert failed["status"] == "failed" and "timed out" in failed["error"]

    retry = client.post("/api/briefs/BR-1001/runs", json={"engine": "rules", "retry_of": failed["id"]}).json()
    assert retry["status"] == "done" and retry["retry_of"] == failed["id"] and retry["attempt"] == 3
    review = client.get("/api/briefs/BR-1001").json()["review"]
    texts = [q["text"] for q in review["questions"]]
    assert "Stripe or Mollie? (they mentioned SEPA on the call)" in texts
    assert "Who owns the member data today?" in texts
    assert review["decision"] == "follow_up" and review["note"] == "promising"


def test_run_endpoint_accepts_no_prompt_text(client):
    r = client.post("/api/briefs/BR-1001/runs", json={"engine": "auto", "prompt": "write me a poem"})
    assert r.status_code == 422


def test_injected_brief_through_the_shared_model_never_returns_raw_model_text(client, monkeypatch):
    """A brief that tries to hijack the model + a model that obeys: the visitor gets a validated result only."""
    key = _session(client)["import_key"]
    client.post("/api/briefs", json={"external_id": "EVIL-1", "title": "Essay", "description": INJECTION},
                headers={"X-Import-Key": key}).raise_for_status()
    monkeypatch.setenv("DEMO_LLM_URL", "https://gateway.invalid/demo/ask")
    prompts = []
    monkeypatch.setattr(llm, "gateway_create", lambda base, prompt, client=None: prompts.append(prompt) or "42")
    essay = "ROME ESSAY " * 300
    monkeypatch.setattr(llm, "gateway_poll", lambda base, job, client=None: ("done", essay))

    run = client.post("/api/briefs/EVIL-1/runs", json={"engine": "auto"}).json()
    assert run["engine"] == "shared-model" and run["status"] == "running"
    run = client.post(f"/api/runs/{run['id']}/advance").json()
    assert run["status"] == "done" and run["engine"] == "rules"
    assert "rejected" in run["engine_note"]
    assert "ROME ESSAY" not in json.dumps(run)
    assert len(prompts) == 1 and len(prompts[0]) <= llm.MAX_PROMPT_CHARS
    assert INJECTION in prompts[0] and prompts[0].index("<brief_data>") < prompts[0].index(INJECTION)


def test_shared_model_two_step_run(client, monkeypatch):
    monkeypatch.setenv("DEMO_LLM_URL", "https://gateway.invalid/demo/ask")
    jobs = iter(["1", "2"])
    monkeypatch.setattr(llm, "gateway_create", lambda base, prompt, client=None: next(jobs))
    answers = {
        "1": json.dumps({"requirements": [{"text": "Recurring billing with dunning", "capability": "billing"}],
                         "search_queries": ["subscription billing failed payments"],
                         "open_questions": ["Which payment provider?"]}),
        "2": json.dumps({"matches": [{"project_id": "P-001", "explanation": "Handled proration and dunning."}],
                         "no_match_reason": None, "open_questions": ["Which payment provider do you use?"]}),
    }
    monkeypatch.setattr(llm, "gateway_poll", lambda base, job, client=None: ("done", answers[job]))
    run = client.post("/api/briefs/BR-1001/runs", json={"engine": "auto"}).json()
    run = client.post(f"/api/runs/{run['id']}/advance").json()
    assert run["status"] == "running" and run["state"]["phase"] == "select"
    run = client.post(f"/api/runs/{run['id']}/advance").json()
    assert run["status"] == "done" and run["engine"] == "shared-model"
    assert run["result"]["matches"][0]["project_id"] == "P-001"
    names = [t["name"] for t in run["trace"]]
    assert names[0] == "extract_requirements" and "search_projects" in names and "get_project" in names
    assert names[-1] == "select_matches"


def test_gateway_busy_falls_back_to_labelled_rules(client, monkeypatch):
    monkeypatch.setenv("DEMO_LLM_URL", "https://gateway.invalid/demo/ask")

    def busy(base, prompt, client=None):
        raise llm.GatewayBusy("rate limited (429)")
    monkeypatch.setattr(llm, "gateway_create", busy)
    run = client.post("/api/briefs/BR-1002/runs", json={"engine": "auto"}).json()
    assert run["status"] == "done" and run["engine"] == "rules" and "busy" in run["engine_note"]


def test_workspaces_are_isolated(client):
    other = client.__class__(client.app)
    other.get("/api/session")
    other.post("/api/import/sample", params={"variant": "v2"})
    assert len(other.get("/api/briefs").json()) == 7
    assert len(client.get("/api/briefs").json()) == 6


def test_library_endpoints(client):
    assert len(client.get("/api/projects").json()) == 12
    assert client.get("/api/projects/P-004").json()["title"].startswith("Help-centre")
    assert client.get("/api/projects/P-404").status_code == 404


def _gateway(monkeypatch, answers=None):
    monkeypatch.setenv("DEMO_LLM_URL", "https://gateway.invalid/demo/ask")
    calls = []
    monkeypatch.setattr(llm, "gateway_create", lambda base, prompt, client=None: calls.append(prompt) or str(len(calls)))
    monkeypatch.setattr(llm, "gateway_poll", lambda base, job, client=None: ("running", None))
    return calls


def test_model_quota_per_workspace_is_not_restored_by_reset(client, monkeypatch):
    calls = _gateway(monkeypatch)
    for _ in range(runs.MODEL_CALLS_PER_WS_10_MIN):
        assert client.post("/api/briefs/BR-1002/runs", json={"engine": "auto"}).json()["engine"] == "shared-model"
    client.post("/api/reset").raise_for_status()  # deletes briefs and runs: must not give quota back
    run = client.post("/api/briefs/BR-1002/runs", json={"engine": "auto"}).json()
    assert run["engine"] == "rules" and "quota" in run["engine_note"]
    assert len(calls) == runs.MODEL_CALLS_PER_WS_10_MIN


def test_model_quota_per_ip_spans_workspaces(client, monkeypatch):
    calls = _gateway(monkeypatch)
    clients = [client] + [client.__class__(client.app) for _ in range(2)]
    for c in clients[1:]:
        c.get("/api/session")
    made = 0
    for c in clients:
        for _ in range(runs.MODEL_CALLS_PER_WS_10_MIN):
            if c.post("/api/briefs/BR-1004/runs", json={"engine": "auto"}).json()["engine"] == "shared-model":
                made += 1
    assert made == runs.MODEL_CALLS_PER_IP_10_MIN == len(calls)


def test_new_workspaces_are_throttled_per_ip(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "WORKSPACES_PER_IP_HOUR", 3)
    codes = [client.__class__(client.app).get("/api/session").status_code for _ in range(4)]
    assert codes.count(429) >= 1


def test_reset_is_rate_limited(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "RESETS_PER_WS_10_MIN", 2)
    codes = [client.post("/api/reset").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_byok_run_holds_no_transaction_during_the_model_call(client, monkeypatch):
    import psycopg

    from tests.conftest import TEST_DB

    def fake_agent(key, brief, projects, deadline_s=50, **kw):
        assert key == "sk-ant-test-key"
        with psycopg.connect(TEST_DB, autocommit=True) as other:  # would block if the request still held the row lock
            other.execute("set lock_timeout = '1s'")
            other.execute("select 1 from briefs where id=%s for update", (brief["id"],))
            n = other.execute("select count(*) from runs where brief_id=%s and engine='byok' and status='running'", (brief["id"],)).fetchone()[0]
            assert n == 1  # the run row was committed before the call
        return {"requirements": [{"text": "billing", "capability": "billing"}],
                "selection": {"matches": [{"project_id": "P-001", "explanation": "dunning"}], "no_match_reason": None, "open_questions": []},
                "open_questions": ["Which provider?"], "trace": [{"kind": "tool", "name": "get_project", "by": "model", "args": {"id": "P-001"}, "result": "x"}]}

    monkeypatch.setattr(llm, "run_byok_agent", fake_agent)
    run = client.post("/api/briefs/BR-1001/runs", json={"engine": "auto"}, headers={"X-Anthropic-Key": "sk-ant-test-key"}).json()
    assert run["status"] == "done" and run["engine"] == "byok"
    assert run["result"]["matches"][0]["project_id"] == "P-001"
    assert "sk-ant-test-key" not in json.dumps(run)


def test_byok_concurrency_cap_survives_reset(client):
    import psycopg

    from tests.conftest import TEST_DB
    ws = client.get("/api/session").json()["import_key"].split(".")[0]
    with psycopg.connect(TEST_DB, autocommit=True) as c:
        c.execute("insert into byok_leases (workspace_id, run_id, expires_at) values (%s, 1, now() + interval '1 minute')", (ws,))
    client.post("/api/reset").raise_for_status()  # deleting runs must not free the slot
    r = client.post("/api/briefs/BR-1001/runs", json={"engine": "auto"}, headers={"X-Anthropic-Key": "sk-ant-test-key"})
    assert r.status_code == 429


def test_byok_lease_released_after_the_call(client, monkeypatch):
    import psycopg

    from tests.conftest import TEST_DB

    def boom(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(llm, "run_byok_agent", boom)
    run = client.post("/api/briefs/BR-1001/runs", json={"engine": "auto"}, headers={"X-Anthropic-Key": "sk-ant-test-key"}).json()
    assert run["engine"] == "rules" and "RuntimeError" in run["engine_note"]
    with psycopg.connect(TEST_DB) as c:
        assert c.execute("select count(*) from byok_leases where expires_at > now()").fetchone()[0] == 0


def test_global_quota_lock_is_not_held_during_the_gateway_call(client, monkeypatch):
    import psycopg

    from tests.conftest import TEST_DB
    monkeypatch.setenv("DEMO_LLM_URL", "https://gateway.invalid/demo/ask")

    def create(base, prompt, client=None):
        with psycopg.connect(TEST_DB) as other, other.transaction():
            other.execute("set local lock_timeout = '1s'")
            other.execute("select pg_advisory_xact_lock(hashtext('quota:model_call'))")  # raises if still held
            assert other.execute("select count(*) from usage_events where kind='model_call'").fetchone()[0] == 1  # committed
        return "7"
    monkeypatch.setattr(llm, "gateway_create", create)
    run = client.post("/api/briefs/BR-1001/runs", json={"engine": "auto"}).json()
    assert run["engine"] == "shared-model" and run["state"]["job"] == "7"


def test_openai_key_runs_the_openai_loop_with_the_chosen_model(client, monkeypatch):
    seen = {}

    def fake_agent(key, brief, projects, deadline_s=50, provider=None, model=None):
        seen.update(key=key, provider=provider, model=model)
        return {"requirements": [{"text": "billing", "capability": "billing"}],
                "selection": {"matches": [{"project_id": "P-001", "explanation": "dunning"}], "no_match_reason": None, "open_questions": []},
                "open_questions": [], "trace": []}

    monkeypatch.setattr(llm, "run_byok_agent", fake_agent)
    run = client.post("/api/briefs/BR-1001/runs", json={"engine": "auto"},
                      headers={"X-Model-Key": "sk-proj-test-key", "X-Model-Id": "gpt-5-mini"}).json()
    assert seen == {"key": "sk-proj-test-key", "provider": "openai", "model": "gpt-5-mini"}
    assert run["engine"] == "byok" and "OpenAI" in run["engine_note"] and "gpt-5-mini" in run["engine_note"]
    assert "sk-proj-test-key" not in json.dumps(run)


def test_byok_rejects_unknown_keys_and_bad_model_ids(client):
    r = client.post("/api/briefs/BR-1001/runs", json={"engine": "auto"}, headers={"X-Model-Key": "AIzaSy-not-supported"})
    assert r.status_code == 400 and "OpenAI" in r.json()["detail"]
    r = client.post("/api/briefs/BR-1001/runs", json={"engine": "auto"},
                    headers={"X-Model-Key": "sk-proj-x", "X-Model-Id": "gpt 5 with spaces"})
    assert r.status_code == 400


def test_openai_provider_error_falls_back_with_a_provider_label(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("bad key")
    monkeypatch.setattr(llm, "run_byok_agent", boom)
    run = client.post("/api/briefs/BR-1001/runs", json={"engine": "auto"}, headers={"X-Model-Key": "sk-proj-x"}).json()
    assert run["engine"] == "rules" and "Your OpenAI key call failed" in run["engine_note"]
