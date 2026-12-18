"""Upsert the project library from backend/app/data/library.json (or a given file) by project id.

    DATABASE_URL=... python -m app.seed_library [path/to/library.json]
"""
import json
import sys
from pathlib import Path

from . import db, rules


def main(argv: list[str]) -> int:
    projects = json.loads(Path(argv[0]).read_text()) if argv else db.load_library_file()
    errors = []
    for p in projects:
        for field in ("id", "title", "summary", "capabilities"):
            if not p.get(field):
                errors.append(f"{p.get('id', '?')}: missing {field}")
        unknown = set(p.get("capabilities", [])) - set(rules.TAXONOMY)
        if unknown:
            errors.append(f"{p.get('id')}: unknown capabilities {sorted(unknown)} (add them to rules.TAXONOMY first)")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    with db.connect() as conn, conn.transaction():
        n = db.seed_projects(conn, projects)
    print(f"Upserted {n} projects.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
