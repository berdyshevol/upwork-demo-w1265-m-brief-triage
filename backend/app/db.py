"""PostgreSQL access (psycopg 3). One short-lived connection per request.

All visitor-written data is keyed by a workspace id (one per browser), so every
visitor gets an isolated sandbox in the shared database and nothing lives in
server memory between requests.
"""
from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DATA_DIR = Path(__file__).parent / "data"

SCHEMA = """
create table if not exists projects (
  id text primary key,
  title text not null,
  sector text not null default '',
  year int,
  summary text not null default '',
  capabilities text[] not null default '{}',
  stack text[] not null default '{}',
  highlights jsonb not null default '[]',
  records jsonb not null default '[]',
  effort text not null default '',
  updated_at timestamptz not null default now()
);
create table if not exists workspaces (
  id uuid primary key,
  created_at timestamptz not null default now()
);
create table if not exists briefs (
  id bigserial primary key,
  workspace_id uuid not null references workspaces(id) on delete cascade,
  external_id text not null,
  title text not null,
  client_label text not null default '',
  received_at text not null default '',
  budget text not null default '',
  deadline text not null default '',
  description text not null default '',
  content_hash text not null,
  revision int not null default 1,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (workspace_id, external_id)
);
create table if not exists brief_imports (
  id bigserial primary key,
  brief_id bigint not null references briefs(id) on delete cascade,
  source text not null,
  outcome text not null,
  revision int not null,
  at timestamptz not null default now()
);
create table if not exists reviews (
  brief_id bigint primary key references briefs(id) on delete cascade,
  decision text not null default 'undecided' check (decision in ('undecided','follow_up','pass')),
  questions jsonb not null default '[]',
  note text not null default '',
  updated_at timestamptz not null default now()
);
create table if not exists runs (
  id bigserial primary key,
  brief_id bigint not null references briefs(id) on delete cascade,
  workspace_id uuid not null references workspaces(id) on delete cascade,
  attempt int not null,
  brief_revision int not null,
  status text not null check (status in ('running','done','failed')),
  engine text not null,
  engine_note text not null default '',
  simulate_timeout boolean not null default false,
  state jsonb not null default '{}',
  result jsonb,
  trace jsonb not null default '[]',
  error text,
  retry_of bigint,
  started_at timestamptz not null default now(),
  finished_at timestamptz
);
create index if not exists runs_brief_idx on runs (brief_id, id desc);
create index if not exists runs_ws_time_idx on runs (workspace_id, started_at);
-- Append-only usage log for quotas. Deliberately no foreign keys: deleting briefs,
-- resetting or purging a workspace must not give its quota back.
create table if not exists usage_events (
  id bigserial primary key,
  kind text not null,
  workspace_id uuid,
  ip text not null default '',
  at timestamptz not null default now()
);
create index if not exists usage_events_kind_at_idx on usage_events (kind, at);
-- In-flight personal-key model calls. No foreign keys: a reset cannot free a slot early.
create table if not exists byok_leases (
  id bigserial primary key,
  workspace_id uuid not null,
  run_id bigint not null,
  expires_at timestamptz not null
);
"""

_schema_ready = False  # per-process memo only; dropping it just re-runs idempotent DDL


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return url


@contextmanager
def connect() -> Iterator[psycopg.Connection]:
    global _schema_ready
    with psycopg.connect(database_url(), row_factory=dict_row, prepare_threshold=None, connect_timeout=10) as conn:
        if not _schema_ready:
            ensure_schema(conn)
            _schema_ready = True
        yield conn


def ensure_schema(conn: psycopg.Connection) -> None:
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(4126512650)")
        conn.execute(SCHEMA)
        if conn.execute("select count(*) as n from projects").fetchone()["n"] == 0:
            seed_projects(conn)


def load_library_file() -> list[dict[str, Any]]:
    return json.loads((DATA_DIR / "library.json").read_text())


def seed_projects(conn: psycopg.Connection, projects: list[dict[str, Any]] | None = None) -> int:
    """Upsert the library by project id (used at first start and by `python -m app.seed_library`)."""
    projects = projects if projects is not None else load_library_file()
    for p in projects:
        conn.execute(
            """insert into projects (id,title,sector,year,summary,capabilities,stack,highlights,records,effort,updated_at)
               values (%(id)s,%(title)s,%(sector)s,%(year)s,%(summary)s,%(capabilities)s,%(stack)s,%(highlights)s,%(records)s,%(effort)s,now())
               on conflict (id) do update set title=excluded.title, sector=excluded.sector, year=excluded.year,
                 summary=excluded.summary, capabilities=excluded.capabilities, stack=excluded.stack,
                 highlights=excluded.highlights, records=excluded.records, effort=excluded.effort, updated_at=now()""",
            {**p, "sector": p.get("sector", ""), "year": p.get("year"), "stack": p.get("stack", []),
             "effort": p.get("effort", ""), "highlights": Jsonb(p.get("highlights", [])),
             "records": Jsonb(p.get("records", []))},
        )
    return len(projects)


def list_projects(conn: psycopg.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("select id,title,sector,year,summary,capabilities,stack,highlights,records,effort from projects order by id").fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------------------- workspaces

def ensure_workspace(conn: psycopg.Connection, ws: str) -> bool:
    """Returns True when the workspace was just created."""
    row = conn.execute("insert into workspaces (id) values (%s) on conflict do nothing returning id", (ws,)).fetchone()
    return row is not None


def workspace_exists(conn: psycopg.Connection, ws: str) -> bool:
    return conn.execute("select 1 from workspaces where id=%s", (ws,)).fetchone() is not None


def purge_old_workspaces(conn: psycopg.Connection, days: int = 7) -> None:
    conn.execute("delete from workspaces where created_at < now() - make_interval(days => %s)", (days,))
    conn.execute("delete from usage_events where at < now() - interval '2 days'")


# --------------------------------------------------------------------------- quotas (append-only usage log)

def quota_lock(conn: psycopg.Connection, key: str) -> None:
    """Serialises check-then-record for one quota key until the transaction ends."""
    conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (key,))


def record_usage(conn: psycopg.Connection, kind: str, ws: str | None, ip: str) -> None:
    conn.execute("insert into usage_events (kind, workspace_id, ip) values (%s,%s,%s)", (kind, ws, ip))


def count_usage(conn: psycopg.Connection, kind: str, minutes: int, *, ws: str | None = None, ip: str | None = None) -> int:
    q = "select count(*) as n from usage_events where kind=%s and at > now() - make_interval(mins => %s)"
    args: list[Any] = [kind, minutes]
    if ws is not None:
        q += " and workspace_id=%s"
        args.append(ws)
    if ip is not None:
        q += " and ip=%s"
        args.append(ip)
    return conn.execute(q, args).fetchone()["n"]


def active_byok_leases(conn: psycopg.Connection, ws: str | None = None) -> int:
    q = "select count(*) as n from byok_leases where expires_at > now()"
    args: tuple[Any, ...] = ()
    if ws:
        q += " and workspace_id=%s"
        args = (ws,)
    return conn.execute(q, args).fetchone()["n"]


def add_byok_lease(conn: psycopg.Connection, ws: str, run_id: int, seconds: int) -> int:
    return conn.execute("insert into byok_leases (workspace_id, run_id, expires_at) values (%s,%s, now() + make_interval(secs => %s)) returning id",
                        (ws, run_id, seconds)).fetchone()["id"]


def release_byok_lease(lease_id: int) -> None:
    with connect() as conn, conn.transaction():
        conn.execute("delete from byok_leases where id=%s or expires_at < now() - interval '1 hour'", (lease_id,))


def reserve(kind: str, ws: str | None, ip: str, limits: list[tuple[int, dict[str, Any]]], minutes: int = 10) -> bool:
    """Check-and-record one unit of a quota in its OWN short committed transaction (separate connection),
    so the global advisory lock is never held across an outbound HTTP call. lock_timeout is a backstop."""
    try:
        with connect() as conn, conn.transaction():
            conn.execute("set local lock_timeout = '3s'")
            quota_lock(conn, f"quota:{kind}")
            for limit, scope in limits:
                if count_usage(conn, kind, minutes, **scope) >= limit:
                    return False
            record_usage(conn, kind, ws, ip)
            return True
    except psycopg.errors.LockNotAvailable:
        return False


def reset_workspace(conn: psycopg.Connection, ws: str) -> None:
    conn.execute("delete from briefs where workspace_id=%s", (ws,))


# --------------------------------------------------------------------------- briefs

BRIEF_FIELDS = ("title", "client_label", "received_at", "budget", "deadline", "description")


def content_hash(rec: dict[str, Any]) -> str:
    raw = json.dumps({k: rec.get(k, "") for k in BRIEF_FIELDS}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def upsert_brief(conn: psycopg.Connection, ws: str, rec: dict[str, Any], source: str) -> dict[str, Any]:
    """Insert or update by (workspace, external_id). Outcome: created | updated | unchanged."""
    h = content_hash(rec)
    row = conn.execute("select id, content_hash, revision from briefs where workspace_id=%s and external_id=%s for update",
                       (ws, rec["external_id"])).fetchone()
    if row is None:
        row = conn.execute(
            """insert into briefs (workspace_id, external_id, title, client_label, received_at, budget, deadline, description, content_hash)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id, revision""",
            (ws, rec["external_id"], *[rec.get(k, "") for k in BRIEF_FIELDS], h)).fetchone()
        conn.execute("insert into reviews (brief_id) values (%s)", (row["id"],))
        outcome = "created"
    elif row["content_hash"] == h:
        outcome = "unchanged"
    else:
        row = conn.execute(
            """update briefs set title=%s, client_label=%s, received_at=%s, budget=%s, deadline=%s, description=%s,
               content_hash=%s, revision=revision+1, updated_at=now() where id=%s returning id, revision""",
            (*[rec.get(k, "") for k in BRIEF_FIELDS], h, row["id"])).fetchone()
        outcome = "updated"
    conn.execute("insert into brief_imports (brief_id, source, outcome, revision) values (%s,%s,%s,%s)",
                 (row["id"], source, outcome, row["revision"]))
    return {"external_id": rec["external_id"], "outcome": outcome, "revision": row["revision"]}


def count_briefs(conn: psycopg.Connection, ws: str) -> int:
    return conn.execute("select count(*) as n from briefs where workspace_id=%s", (ws,)).fetchone()["n"]


def list_briefs(conn: psycopg.Connection, ws: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """select b.external_id, b.title, b.client_label, b.received_at, b.revision, b.updated_at,
                  r.decision,
                  (select count(*) from brief_imports i where i.brief_id=b.id) as import_count,
                  lr.status as run_status, lr.brief_revision as run_revision,
                  coalesce(jsonb_array_length(lr.result->'matches'), 0) as match_count
           from briefs b join reviews r on r.brief_id=b.id
           left join lateral (select status, result, brief_revision from runs where brief_id=b.id order by id desc limit 1) lr on true
           where b.workspace_id=%s order by b.external_id""", (ws,)).fetchall()
    return [dict(r) for r in rows]


def get_brief(conn: psycopg.Connection, ws: str, external_id: str, lock: bool = False) -> dict[str, Any] | None:
    q = "select * from briefs where workspace_id=%s and external_id=%s" + (" for update" if lock else "")
    row = conn.execute(q, (ws, external_id)).fetchone()
    return dict(row) if row else None


def brief_imports(conn: psycopg.Connection, brief_id: int) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "select source, outcome, revision, at from brief_imports where brief_id=%s order by id desc limit 10", (brief_id,)).fetchall()]


# --------------------------------------------------------------------------- reviews

def get_review(conn: psycopg.Connection, brief_id: int, lock: bool = False) -> dict[str, Any]:
    row = conn.execute("select decision, questions, note, updated_at from reviews where brief_id=%s" + (" for update" if lock else ""),
                       (brief_id,)).fetchone()
    return dict(row)


def save_review(conn: psycopg.Connection, brief_id: int, decision: str, questions: list[dict[str, Any]], note: str) -> None:
    conn.execute("update reviews set decision=%s, questions=%s, note=%s, updated_at=now() where brief_id=%s",
                 (decision, Jsonb(questions), note, brief_id))


# --------------------------------------------------------------------------- runs

RUN_COLS = "id, brief_id, workspace_id, attempt, brief_revision, status, engine, engine_note, simulate_timeout, state, result, trace, error, retry_of, started_at, finished_at"


def insert_run(conn: psycopg.Connection, ws: str, brief: dict[str, Any], *, engine: str, simulate_timeout: bool,
               retry_of: int | None) -> dict[str, Any]:
    attempt = conn.execute("select count(*) as n from runs where brief_id=%s", (brief["id"],)).fetchone()["n"] + 1
    row = conn.execute(
        f"""insert into runs (brief_id, workspace_id, attempt, brief_revision, status, engine, simulate_timeout, retry_of)
            values (%s,%s,%s,%s,'running',%s,%s,%s) returning {RUN_COLS}""",
        (brief["id"], ws, attempt, brief["revision"], engine, simulate_timeout, retry_of)).fetchone()
    return dict(row)


def update_run(conn: psycopg.Connection, run_id: int, **fields: Any) -> dict[str, Any]:
    sets, vals = [], []
    for k, v in fields.items():
        sets.append(f"{k}=%s")
        vals.append(Jsonb(v) if k in ("state", "result", "trace") else v)
    if fields.get("status") in ("done", "failed"):
        sets.append("finished_at=now()")
    row = conn.execute(f"update runs set {', '.join(sets)} where id=%s returning {RUN_COLS}", (*vals, run_id)).fetchone()
    return dict(row)


def get_run(conn: psycopg.Connection, ws: str, run_id: int, lock: bool = False) -> dict[str, Any] | None:
    row = conn.execute(f"select {RUN_COLS} from runs where id=%s and workspace_id=%s" + (" for update skip locked" if lock else ""),
                       (run_id, ws)).fetchone()
    return dict(row) if row else None


def runs_for_brief(conn: psycopg.Connection, brief_id: int) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(f"select {RUN_COLS} from runs where brief_id=%s order by id desc limit 10", (brief_id,)).fetchall()]
