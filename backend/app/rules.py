"""Deterministic pieces of the triage agent.

- the capability taxonomy shared by briefs and the project library,
- the two agent tools: search_projects(query) and get_project(id),
- a rules-based requirement extractor + open-question checks,
- a rules-based planner/selector used when no model is available.

Everything here is pure: input data in, plain dicts out. The model-driven
engines reuse the tools and the validators; only the "thinking" differs.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

Project = dict[str, Any]

TAXONOMY: dict[str, dict[str, Any]] = {
    "billing": {
        "label": "Subscription billing & payments",
        "keywords": ["subscription", "subscriptions", "billing", "recurring", "monthly or yearly plan", "paid plans",
                     "yearly plan", "monthly plan", "payment", "payments", "card payment", "invoice", "invoices",
                     "dunning", "checkout", "proration", "direct debit", "sepa", "pay online", "pay out", "commission"],
    },
    "auth_sso": {
        "label": "Accounts, SSO & roles",
        "keywords": ["sign up", "signup", "login", "log in", "single sign-on", "sso", "roles", "permissions",
                     "user accounts", "accounts", "back office"],
    },
    "booking": {
        "label": "Booking & scheduling",
        "keywords": ["book", "booking", "bookings", "appointment", "appointments", "calendar", "calendars",
                     "scheduling", "reschedule", "reservation", "classes"],
    },
    "ecommerce": {
        "label": "Catalogue & online ordering",
        "keywords": ["catalogue", "catalog", "order", "orders", "ordering", "cart", "shop", "products",
                     "spare parts", "price list", "prices"],
    },
    "erp_crm": {
        "label": "ERP / CRM integration",
        "keywords": ["erp", "crm", "sap", "odoo", "hubspot", "salesforce", "dynamics", "synced", "sync",
                     "warehouse system", "accounting system"],
    },
    "multilingual": {
        "label": "Multilingual content",
        "keywords": ["multilingual", "german", "english", "french", "languages", "translation", "translations"],
    },
    "ai_assistant": {
        "label": "AI assistant with retrieval",
        "keywords": ["ai", "assistant", "chatbot", "llm", "gpt", "rag", "retrieval", "help articles",
                     "knowledge base", "cite", "drafts answers"],
    },
    "document_processing": {
        "label": "Document processing (PDF / OCR)",
        "keywords": ["pdf", "pdfs", "ocr", "scanned", "documents", "document"],
    },
    "mobile": {
        "label": "Mobile app / PWA",
        "keywords": ["mobile", "ios", "android", "app store", "pwa", "offline", "from their phone", "phone"],
    },
    "notifications": {
        "label": "Email / SMS notifications",
        "keywords": ["sms", "reminder", "reminders", "email", "emails", "notifications", "push"],
    },
    "analytics": {
        "label": "Dashboards & reporting",
        "keywords": ["dashboard", "dashboards", "kpi", "kpis", "reporting", "reports", "analytics", "charts"],
    },
    "cms": {
        "label": "Website & CMS",
        "keywords": ["cms", "website", "landing pages", "blog", "editors"],
    },
    "data_migration": {
        "label": "Data migration",
        "keywords": ["migrate", "migration", "legacy", "access database", "historical data", "years of data",
                     "old system"],
    },
    "gdpr": {
        "label": "GDPR & EU hosting",
        "keywords": ["gdpr", "dsgvo", "data protection", "hosted in the eu", "eu hosting", "privacy",
                     "patient data"],
    },
    "marketplace": {
        "label": "Two-sided marketplace & payouts",
        "keywords": ["marketplace", "vendors", "payouts", "pay the guides", "commission", "sellers"],
    },
}

PAYMENT_PROVIDERS = ["stripe", "mollie", "paddle", "adyen", "paypal", "braintree", "chargebee", "recurly",
                     "gocardless", "klarna"]
ERP_CRM_SYSTEMS = ["sap", "odoo", "dynamics", "navision", "business central", "hubspot", "salesforce",
                   "pipedrive", "zoho", "datev", "sage", "lexware", "weclapp"]
LANGUAGE_NAMES = ["german", "english", "french", "italian", "spanish", "dutch", "polish"]
HOSTING_WORDS = ["aws", "azure", "gcp", "hetzner", "ionos", "on-premise", "on premise", "own server"]

STOPWORDS = set("""a an and are as at be by for from has have in is it its of on or our the to we with our
need needs should must can will they them their this that into out per each every about around also only than
want would what when which who how all any some more most other such no not new one two""".split())


def _norm(text: str) -> str:
    return " " + re.sub(r"\s+", " ", text.lower()) + " "


def _has(text_norm: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", text_norm) is not None


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS and len(t) > 1]


def capabilities_in(text: str) -> dict[str, list[str]]:
    """Capability key -> keywords that triggered it (in taxonomy order)."""
    n = _norm(text)
    found: dict[str, list[str]] = {}
    for key, spec in TAXONOMY.items():
        hits = [k for k in spec["keywords"] if _has(n, k)]
        if hits:
            found[key] = hits
    return found


def brief_text(brief: dict[str, Any]) -> str:
    return f"{brief.get('title', '')}. {brief.get('description', '')}"


# --------------------------------------------------------------------------- requirements + questions

def extract_requirements(brief: dict[str, Any]) -> list[dict[str, str]]:
    caps = capabilities_in(brief_text(brief))
    return [
        {"capability": key, "text": "brief mentions: " + ", ".join(f'"{h}"' for h in hits[:3])}
        for key, hits in caps.items()
    ]


def open_questions(brief: dict[str, Any], capability_keys: Iterable[str] | None = None) -> list[str]:
    text = brief_text(brief)
    n = _norm(text)
    caps = set(capability_keys) if capability_keys is not None else set(capabilities_in(text))
    q: list[str] = []
    if "billing" in caps:
        if not any(_has(n, p) for p in PAYMENT_PROVIDERS):
            q.append("The brief needs billing but names no payment provider. Which one should we integrate "
                     "(Stripe, Mollie, Paddle ...), or is that still open?")
        if not any(_has(n, w) for w in ["vat", "tax", "taxes"]):
            q.append("Do invoices need VAT handling (business customers with VAT IDs, EU reverse charge)?")
    if "erp_crm" in caps and not any(_has(n, s) for s in ERP_CRM_SYSTEMS):
        q.append("Which ERP / CRM system and version do we integrate with, and is there an API or only file exports?")
    if "multilingual" in caps:
        named = [l for l in LANGUAGE_NAMES if _has(n, l)]
        if not named:
            q.append("Which languages are needed at launch?")
        q.append("Who provides and maintains the translations?")
    if "ai_assistant" in caps and not any(_has(n, w) for w in ["evaluation", "accuracy", "test questions"]):
        q.append("How will answer quality be judged? Can the team share 30-50 real questions with expected answers?")
    if "booking" in caps and not any(_has(n, w) for w in ["google calendar", "outlook", "practice management"]):
        q.append("Should bookings sync with an existing calendar or practice-management system?")
    if "mobile" in caps and not any(_has(n, w) for w in ["ios", "android", "pwa", "native"]):
        q.append("Native iOS/Android apps, or a mobile-friendly web app (PWA)?")
    if "gdpr" in caps and not any(_has(n, w) for w in HOSTING_WORDS):
        q.append("Is there a required hosting provider or region, and who signs the data-processing agreement?")
    if "data_migration" in caps and not any(_has(n, w) for w in ["rows", "records", "gb", "sample export"]):
        q.append("How much data is involved, and can we get a sample export before quoting?")
    if "marketplace" in caps and not any(_has(n, w) for w in ["stripe connect", "kyc", "identity"]):
        q.append("Who handles payouts and identity checks for sellers (e.g. a Connect-style payment account)?")
    if not caps:
        q.append("This brief does not map to anything in our project library. Do we want to bid on it at all, "
                 "or refer it to a partner?")
    if not (brief.get("budget") or "").strip():
        q.append("What budget range should the quote fit into?")
    if not (brief.get("deadline") or "").strip():
        q.append("Is there a target launch date or a hard deadline?")
    return q


# --------------------------------------------------------------------------- the two agent tools

SEARCH_LIMIT = 5
MIN_SEARCH_SCORE = 2


def _project_text(p: Project) -> str:
    hl = " ".join(h["text"] for h in p.get("highlights", []))
    return f"{p['title']} {p.get('summary', '')} {hl}"


def search_projects(projects: list[Project], query: str) -> list[dict[str, Any]]:
    """Tool 1. Ranked short hits for a free-text query (capability match + word overlap)."""
    query = (query or "")[:200]
    qcaps = set(capabilities_in(query))
    for key, spec in TAXONOMY.items():  # a query may also name a capability by its label
        if spec["label"].lower() in query.lower():
            qcaps.add(key)
    qtok = set(tokens(query))
    hits = []
    for p in projects:
        pcaps = set(p.get("capabilities", []))
        cap_overlap = qcaps & pcaps
        word_overlap = qtok & set(tokens(_project_text(p)))
        score = 3 * len(cap_overlap) + len(word_overlap)
        if score >= MIN_SEARCH_SCORE:
            hits.append({
                "id": p["id"],
                "title": p["title"],
                "score": score,
                "matched_capabilities": sorted(cap_overlap),
                "snippet": p.get("summary", "")[:160],
            })
    hits.sort(key=lambda h: (-h["score"], h["id"]))
    return hits[:SEARCH_LIMIT]


def get_project(projects: list[Project], project_id: str) -> Project | None:
    """Tool 2. Full record of one past engagement, or None."""
    for p in projects:
        if p["id"] == (project_id or "").strip().upper():
            return p
    return None


def record_links(p: Project) -> list[dict[str, str]]:
    links = [{"label": r["label"], "url": f"/#/library/{p['id']}?section={r['anchor']}"} for r in p.get("records", [])]
    links.append({"label": "JSON record", "url": f"/api/projects/{p['id']}"})
    return links


# --------------------------------------------------------------------------- rules-based agent

MAX_MATCHES = 3
MIN_MATCH_SCORE = 6
# A secondary match must be at least this share of the best match's score.
MIN_RELATIVE_SCORE = 0.5
# A capability the brief names with fewer distinct keywords than this is an incidental mention
# ("dealers see their invoices"), not a requirement a past project can be evidence for on its own.
STRONG_CAP_HITS = 2
# Capabilities almost every project has; matching only on these is not evidence.
GENERIC_CAPS = {"auth_sso", "notifications", "gdpr"}


def is_real_overlap(covered: set[str], strong_caps: set[str]) -> bool:
    """Evidence needs a substantive (non-generic) capability that the brief really asks for, i.e. names with
    at least STRONG_CAP_HITS distinct keywords. Overlap on generic or incidental mentions is not evidence."""
    return bool((covered - GENERIC_CAPS) & strong_caps)


def plan_queries(brief: dict[str, Any], requirements: list[dict[str, str]]) -> list[str]:
    qs = [TAXONOMY[r["capability"]]["label"] for r in requirements if r.get("capability") in TAXONOMY]
    if not qs:
        qs = [" ".join(tokens(brief.get("title", ""))[:6]) or "project"]
    return qs[:5]


def explain_match(p: Project, covered: list[str]) -> str:
    labels = [TAXONOMY[c]["label"] for c in covered if c in TAXONOMY]
    key = set(covered) - GENERIC_CAPS or set(covered)
    ranked = sorted(p.get("highlights", []), key=lambda h: -len(set(h.get("caps", [])) & key))
    hl = [h["text"] for h in ranked if set(h.get("caps", [])) & key][:2]
    evidence = " ".join(hl) if hl else p.get("summary", "")
    return f"Covers {', '.join(labels)}. Evidence: {evidence}"


def run_rules_agent(brief: dict[str, Any], projects: list[Project]) -> dict[str, Any]:
    """Plan -> search_projects per requirement -> get_project for top candidates -> select <= 3 or none."""
    trace: list[dict[str, Any]] = []
    requirements = extract_requirements(brief)
    strong_caps = {k for k, hits in capabilities_in(brief_text(brief)).items() if len(hits) >= STRONG_CAP_HITS}
    trace.append({"kind": "step", "name": "extract_requirements", "by": "rules engine",
                  "args": {"brief": brief.get("external_id")},
                  "result": f"{len(requirements)} requirement(s): " + ", ".join(r["capability"] for r in requirements)})
    brief_caps = [r["capability"] for r in requirements]

    agg: dict[str, dict[str, Any]] = {}
    for q in plan_queries(brief, requirements):
        hits = search_projects(projects, q)
        trace.append({"kind": "tool", "name": "search_projects", "by": "rules engine", "args": {"query": q},
                      "result": [f"{h['id']} ({h['score']})" for h in hits] or "no hits"})
        for h in hits:
            a = agg.setdefault(h["id"], {"score": 0, "covered": set()})
            a["score"] += h["score"]
            a["covered"] |= set(h["matched_capabilities"]) & set(brief_caps)

    ranked = sorted(agg.items(), key=lambda kv: (-len(kv[1]["covered"]), -kv[1]["score"], kv[0]))
    candidates = [(pid, a) for pid, a in ranked if a["covered"]][:4]
    eligible = []
    for pid, a in candidates:
        p = get_project(projects, pid)
        trace.append({"kind": "tool", "name": "get_project", "by": "rules engine", "args": {"id": pid},
                      "result": p["title"] if p else "not found"})
        if p and a["score"] >= MIN_MATCH_SCORE and is_real_overlap(a["covered"], strong_caps):
            eligible.append((p, a))
    best = max((a["score"] for _, a in eligible), default=0)
    matches = []
    for p, a in eligible:
        if a["score"] < MIN_RELATIVE_SCORE * best or len(matches) >= MAX_MATCHES:
            continue
        covered = [c for c in brief_caps if c in a["covered"]]
        matches.append({"project_id": p["id"], "title": p["title"], "score": a["score"],
                        "covered": covered, "explanation": explain_match(p, covered), "records": record_links(p)})

    no_match_reason = None
    if not matches:
        closest = ranked[0][0] if ranked else None
        no_match_reason = ("No relevant past project. " +
                           (f"The closest search hit ({closest}) only overlaps on generic or incidental "
                            "requirements, so it is not offered as evidence." if closest else "No search returned a project above the threshold."))
    return {
        "requirements": requirements,
        "matches": matches,
        "no_match_reason": no_match_reason,
        "questions": open_questions(brief, brief_caps),
        "trace": trace,
    }
