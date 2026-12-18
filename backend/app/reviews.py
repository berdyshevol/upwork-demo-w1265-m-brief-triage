"""Reviewer questions: agent suggestions merged without ever overwriting reviewer edits."""
from __future__ import annotations

import secrets
from typing import Any

MAX_QUESTIONS = 20
MAX_TEXT = 300


def new_id() -> str:
    return secrets.token_hex(4)


def merge_questions(existing: list[dict[str, Any]], generated: list[str]) -> list[dict[str, Any]]:
    """Keep every reviewer-written or reviewer-edited question; replace untouched agent suggestions.
    An untouched suggestion the agent makes again keeps its id and position, so a re-run or retry does not
    reshuffle the list the reviewer is looking at."""
    regenerated = {t.strip().casefold() for t in generated if t.strip()}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for q in existing:
        key = q["text"].strip().casefold()
        if q.get("origin") == "reviewer" or q.get("edited") or (key in regenerated and key not in seen):
            out.append(q)
            seen.add(key)
    for text in generated:
        key = text.strip().casefold()
        if key and key not in seen:
            seen.add(key)
            out.append({"id": new_id(), "text": text.strip()[:MAX_TEXT], "origin": "agent", "edited": False})
    return out[:MAX_QUESTIONS]


def clean_questions(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        raise ValueError("questions must be a list")
    out = []
    for q in items[:MAX_QUESTIONS]:
        if not isinstance(q, dict):
            continue
        text = str(q.get("text", "")).strip()[:MAX_TEXT]
        if not text:
            continue
        origin = "reviewer" if q.get("origin") == "reviewer" else "agent"
        qid = str(q.get("id") or new_id())[:16]
        out.append({"id": qid, "text": text, "origin": origin, "edited": bool(q.get("edited"))})
    return out
