import csv
import json
from pathlib import Path

from app import rules

DATA = Path(__file__).parents[1] / "app" / "data"
PROJECTS = json.loads((DATA / "library.json").read_text())
BRIEFS = {r["external_id"]: r for r in csv.DictReader(open(DATA / "sample_briefs_v2.csv"))}


def test_library_has_twelve_projects_with_known_capabilities():
    assert len(PROJECTS) == 12
    for p in PROJECTS:
        assert set(p["capabilities"]) <= set(rules.TAXONOMY)


def test_billing_without_provider_becomes_open_question():
    b = {"title": "Portal", "description": "Members pay a monthly subscription; failed payments get reminders.",
         "budget": "10k", "deadline": "May"}
    assert any("payment provider" in q for q in rules.open_questions(b))


def test_named_provider_removes_the_provider_question():
    b = {"title": "Portal", "description": "Monthly subscription billed through Stripe, invoices with VAT.",
         "budget": "10k", "deadline": "May"}
    assert not any("payment provider" in q for q in rules.open_questions(b))


def test_missing_budget_and_deadline_are_questions():
    qs = rules.open_questions({"title": "x", "description": "a website", "budget": "", "deadline": ""})
    assert any("budget" in q for q in qs) and any("deadline" in q for q in qs)


def test_billing_brief_surfaces_the_subscription_project_first():
    r = rules.run_rules_agent(BRIEFS["BR-1001"], PROJECTS)
    assert r["matches"][0]["project_id"] == "P-001"
    assert 1 <= len(r["matches"]) <= 3


def test_every_match_has_explanation_and_source_links():
    for b in BRIEFS.values():
        for m in rules.run_rules_agent(b, PROJECTS)["matches"]:
            assert m["explanation"].startswith("Covers ")
            assert any(l["url"].startswith("/#/library/" + m["project_id"]) for l in m["records"])
            assert any(l["url"] == f"/api/projects/{m['project_id']}" for l in m["records"])


def test_unrelated_brief_says_no_relevant_project():
    r = rules.run_rules_agent(BRIEFS["BR-1003"], PROJECTS)
    assert r["matches"] == []
    assert r["no_match_reason"].startswith("No relevant past project")


def test_trace_uses_only_the_two_tools():
    r = rules.run_rules_agent(BRIEFS["BR-1002"], PROJECTS)
    assert {t["name"] for t in r["trace"] if t["kind"] == "tool"} == {"search_projects", "get_project"}


def test_search_projects_and_get_project():
    hits = rules.search_projects(PROJECTS, "subscription billing failed payments")
    assert hits and hits[0]["id"] in {"P-001", "P-006"}
    assert len(hits) <= rules.SEARCH_LIMIT
    assert rules.search_projects(PROJECTS, "zzz qqq") == []
    assert rules.get_project(PROJECTS, "p-004")["id"] == "P-004"
    assert rules.get_project(PROJECTS, "P-999") is None


def test_generic_only_overlap_is_not_a_match():
    b = {"title": "Login page", "description": "Users need a login and email notifications.", "budget": "", "deadline": ""}
    assert rules.run_rules_agent(b, PROJECTS)["matches"] == []


def test_incidental_mention_does_not_force_a_weak_match():
    # Review finding: a dealer portal that only mentions invoices once got "Ticketing marketplace" as evidence.
    for text in ["Dealer portal: dealers log in, see their invoices and order history.",
                 "A dealer portal where our dealers can download invoices and delivery notes and see order status."]:
        r = rules.run_rules_agent({"title": "Dealer portal", "description": text, "budget": "", "deadline": ""}, PROJECTS)
        assert r["matches"] == [], text
        assert r["no_match_reason"].startswith("No relevant past project")


def test_extra_invoice_mention_keeps_only_the_real_match():
    b = dict(BRIEFS["BR-1002"])
    b["description"] += " Dealers also download their invoices."
    ids = [m["project_id"] for m in rules.run_rules_agent(b, PROJECTS)["matches"]]
    assert ids == ["P-002"]


def test_secondary_matches_are_not_far_weaker_than_the_best():
    for b in BRIEFS.values():
        ms = rules.run_rules_agent(b, PROJECTS)["matches"]
        if ms:
            best = max(m["score"] for m in ms)
            assert all(m["score"] >= rules.MIN_RELATIVE_SCORE * best for m in ms)
            assert all(m["score"] >= rules.MIN_MATCH_SCORE for m in ms)


def test_match_chips_are_unique():
    for b in BRIEFS.values():
        for m in rules.run_rules_agent(b, PROJECTS)["matches"]:
            assert len(m["covered"]) == len(set(m["covered"]))
