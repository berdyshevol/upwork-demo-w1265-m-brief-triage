# Brief Triage: inquiry review demo

Live demo: https://upwork-demo-w1265-m-brief-triage.vercel.app

A reviewer opens a project brief, sees which past projects are relevant (with links to the source records), gets
the open questions to ask before quoting, and marks the inquiry **Follow up** or **Pass**. All client communication
stays manual.

**All data is fictional sample data**: briefs, clients and the 12-project library are invented for this demo.

## What the demo shows (the "first milestone")

| Case | Where |
|---|---|
| Import briefs from CSV (upload or sample file) and from `POST /api/briefs` | Import briefs, REST API tabs |
| Same brief arrives twice: matched by `external_id`, updated (revision +1), never duplicated | Walkthrough card 1 |
| Agent run: requirements, up to 3 past projects with explanations + source links, open questions, tool trace | Walkthrough card 2 (BR-1001) |
| Nothing fits: "No relevant past project" instead of a forced match | Walkthrough card 3 (BR-1003) |
| AI service times out: run marked failed, Retry, reviewer edits preserved | Walkthrough card 4 |

## Architecture

```
React + TypeScript (Vite, Tailwind)  ──/api/*──►  FastAPI (backend/app)  ──►  PostgreSQL
                                                      │
                                                      ├─ agent tools: search_projects(query), get_project(id)
                                                      └─ model: Claude via a shared text gateway (no key in this repo),
                                                         or the visitor's own OpenAI / Anthropic key, or the rules engine
```

- `backend/app/main.py`: HTTP API. `db.py`: schema + queries (psycopg 3). `importer.py`: CSV/REST validation.
- `backend/app/rules.py`: capability taxonomy, the two tools, rules-based extraction / questions / matching.
- `backend/app/llm.py`: server-built prompts, strict output validators, gateway client, native tool-use loop (own key).
- `backend/app/runs.py`: run state machine (running → done | failed), persisted in Postgres; retry = a new run that
  references the failed one. Reviewer questions live in `reviews`, separate from runs, so a failed run or a retry never
  touches them; agent suggestions are merged in without overwriting anything the reviewer wrote or edited. In the
  browser, edits are saved while typing (debounced) and a refresh after a run never overwrites a question that still
  has unsaved changes (`src/lib/questions.ts` `mergeServerQuestions`).
- Every browser gets its own sandbox (`workspace_id`) in the shared database; sandboxes are deleted after 7 days.

### How the model is used

| Engine | When | Who decides the tool calls |
|---|---|---|
| Shared model (Claude, no key) | default on the live demo | model plans the `search_projects` queries (call 1), the loop runs them and `get_project` on the top hits, model selects ≤ 3 and explains (call 2) |
| Your OpenAI or Anthropic key | key pasted in the UI (provider detected from `sk-` / `sk-ant-`) | native tool use (OpenAI function calling / Anthropic tool use): the model calls `search_projects` / `get_project` itself. Model id: optional field in the UI, else `BYOK_OPENAI_MODEL` / `BYOK_ANTHROPIC_MODEL`, else `gpt-5` / `claude-opus-5-5` |
| Rules engine | gateway busy / not configured, or chosen | deterministic code; always labelled as such on the result |

Safety: the browser only sends a brief id. Prompts are built on the server from stored, size-capped records; brief
text is wrapped as data; model output must parse into a fixed JSON schema with capped fields, and a model can only cite
project ids the tools actually returned. Anything else falls back to the rules engine with a visible note.
`backend/tests/test_llm.py` and `test_api.py::test_injected_brief_*` cover this.

## Run locally

```bash
DEMO_HANDLE_SECRET=$(openssl rand -hex 32) docker compose up --build    # app + Postgres on http://localhost:8000
```

Without Docker:

```bash
uv venv .venv && uv pip install -p .venv/bin/python -r backend/requirements-dev.txt
npm install
DATABASE_URL=postgresql://... DEMO_HANDLE_SECRET=$(openssl rand -hex 32) COOKIE_SECURE=0 npm run api   # FastAPI on :8000
npm run dev                                    # Vite on :5173, proxies /api
```

Environment: `DATABASE_URL` (required), `DEMO_HANDLE_SECRET` (required, random, 16+ chars: signing key for the sandbox
cookie / import key; missing or placeholder values fail closed), `COOKIE_SECURE=0` only for plain-http local runs,
`DEMO_LLM_URL` (optional shared model gateway; unset = rules engine), `BYOK_OPENAI_MODEL` / `BYOK_ANTHROPIC_MODEL` (optional default model ids for a visitor's own key).

Abuse limits (counted in an append-only `usage_events` table, so deleting or resetting data never restores quota):
shared-model calls per sandbox / per IP / globally per 10 minutes, runs per sandbox, resets per sandbox, new sandboxes
per IP per hour and per day, and at most one personal-key run per sandbox (four globally) at a time. A personal-key
model loop runs outside any database transaction, with the remaining time budget as each call's timeout.

## Tests

```bash
npm run test:api     # pytest: rules, validators/injection, API contracts on a real Postgres (TEST_DATABASE_URL)
npm test             # vitest: front-end helpers
npm run e2e          # Playwright against the production build (vite build + preview + FastAPI), 1440px and 390px
E2E_BASE_URL=https://upwork-demo-w1265-m-brief-triage.vercel.app npx playwright test   # same suite against live
```

## Updating the project library

The library is the evidence the agent may cite. It lives in PostgreSQL (`projects` table) and is seeded from
`backend/app/data/library.json`.

1. Edit `backend/app/data/library.json`. One object per past project:
   - `id` (stable, e.g. `P-013`; the upsert key), `title`, `sector`, `year`, `summary`
   - `capabilities`: keys from `TAXONOMY` in `backend/app/rules.py` (e.g. `billing`, `erp_crm`). A new kind of work
     needs a new taxonomy key with its keywords first.
   - `highlights`: concrete things that were done, each tagged with the capabilities it proves. These become the
     match explanations, so write them as evidence ("Failed-payment dunning: three retries ...").
   - `records`: source records the match links to (`label` + `anchor`). In a real deployment these are URLs to
     your case study, repo, retro or ticket.
2. Load it: `cd backend && DATABASE_URL=... python -m app.seed_library` (validates, then upserts by `id`; existing
   projects are updated, new ones added, nothing is duplicated). With Docker:
   `docker compose exec app python -m app.seed_library`.
3. Re-run the agent on a few known briefs and check the matches still make sense (the rules and API tests contain
   fixed expectations, e.g. the billing brief must surface P-001).

To retire a project, delete its row (`delete from projects where id = 'P-007'`) and remove it from the JSON file.
