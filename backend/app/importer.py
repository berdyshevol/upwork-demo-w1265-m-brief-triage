"""Brief validation shared by the CSV and REST imports."""
from __future__ import annotations

import csv
import io
import re
from typing import Any

MAX_ROWS = 50
MAX_CSV_BYTES = 64_000
LIMITS = {"title": 140, "client_label": 120, "received_at": 40, "budget": 80, "deadline": 80, "description": 2000}
EXTERNAL_ID = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
COLUMNS = ["external_id", "title", "client_label", "received_at", "budget", "deadline", "description"]


class ImportError_(ValueError):
    pass


def clean_record(raw: dict[str, Any]) -> tuple[dict[str, str] | None, str | None]:
    """-> (record, None) or (None, error). Text is trimmed, whitespace collapsed and capped."""
    if not isinstance(raw, dict):
        return None, "row is not an object"
    ext = str(raw.get("external_id") or raw.get("id") or "").strip()
    if not EXTERNAL_ID.match(ext):
        return None, "external_id missing or invalid (letters, digits, . _ - ; max 40)"
    rec = {"external_id": ext}
    for k, cap in LIMITS.items():
        v = raw.get(k)
        v = "" if v is None else re.sub(r"\s+", " ", str(v)).strip()
        if len(v) > cap:
            return None, f"{k} is longer than {cap} characters"
        rec[k] = v
    if not rec["title"]:
        return None, "title is required"
    if not rec["description"]:
        return None, "description is required"
    return rec, None


def parse_csv(text: str) -> list[dict[str, Any]]:
    if len(text.encode()) > MAX_CSV_BYTES:
        raise ImportError_(f"CSV is larger than {MAX_CSV_BYTES // 1000} KB")
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if not reader.fieldnames or "external_id" not in [f.strip() for f in reader.fieldnames]:
        raise ImportError_("CSV needs a header row with at least: external_id, title, description")
    rows = []
    for i, row in enumerate(reader):
        if i >= MAX_ROWS:
            raise ImportError_(f"at most {MAX_ROWS} rows per import")
        rows.append({(k or "").strip(): v for k, v in row.items()})
    return rows
