# -*- coding: utf-8 -*-
"""verify_gates.py — per-gate verification for ticket S2-TAX-001 acceptance.

Each gate is a mechanical check against a real PostgreSQL 16 server.
Environment:
  TEST_DATABASE_URL  (default: postgresql+psycopg2://postgres@127.0.0.1:5433/taxonomy_gates)
  PGHOST/PGPORT/PGUSER + PGPASSWORD are used for the psql checks; defaults fit
  the local verification setup (127.0.0.1:5433, user postgres, trust auth).
Exit code 0 = all gates pass.
"""
from __future__ import annotations

import os
import subprocess
import sys
import uuid

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg2://postgres@127.0.0.1:5433/taxonomy_gates",
)
DB_NAME = TEST_URL.rsplit("/", 1)[-1]
PSQL = os.environ.get("PSQL_BIN", "psql")
PY = sys.executable

results: list[tuple[str, bool, str]] = []


def gate(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def run(cmd: list[str], env: dict | None = None):
    e = os.environ.copy()
    if env:
        e.update(env)
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=e, cwd=BASE_DIR)


def psql_db(db: str, sql: str) -> subprocess.CompletedProcess:
    return run([PSQL, "-h", os.environ.get("PGHOST", "127.0.0.1"),
                "-p", os.environ.get("PGPORT", "5433"),
                "-U", os.environ.get("PGUSER", "postgres"),
                "-d", db, "-v", "ON_ERROR_STOP=1", "-c", sql])


def psql_admin(sql: str) -> subprocess.CompletedProcess:
    return run([PSQL, "-h", os.environ.get("PGHOST", "127.0.0.1"),
                "-p", os.environ.get("PGPORT", "5433"),
                "-U", os.environ.get("PGUSER", "postgres"),
                "-d", "postgres", "-c", sql])


def main() -> None:
    r = psql_admin(f'DROP DATABASE IF EXISTS "{DB_NAME}"')
    if r.returncode != 0:
        print("FATAL: cannot drop gates database:", (r.stderr or "").strip())
        sys.exit(1)
    r = psql_admin(f'CREATE DATABASE "{DB_NAME}"')
    if r.returncode != 0:
        print("FATAL: cannot create gates database:", (r.stderr or "").strip())
        sys.exit(1)

    env = {"DATABASE_URL": TEST_URL}

    # AC1 — alembic upgrade head / downgrade -1 / upgrade head, all exit 0.
    r1 = run([PY, "-m", "alembic", "upgrade", "head"], env)
    gate("G1 alembic upgrade head", r1.returncode == 0, f"exit={r1.returncode}")

    r2 = run([PY, "-m", "alembic", "downgrade", "-1"], env)
    gate("G2 alembic downgrade -1", r2.returncode == 0, f"exit={r2.returncode}")

    r3 = run([PY, "-m", "alembic", "upgrade", "head"], env)
    gate("G3 alembic upgrade head (again)", r3.returncode == 0, f"exit={r3.returncode}")

    # Seed one dictionary for the raw-SQL rejection gates.
    seed = psql_db(DB_NAME,
                   "INSERT INTO taxonomy_dict (org_id, site_id, code, name, max_depth, owner_role) "
                   "VALUES (gen_random_uuid(), gen_random_uuid(), 'demand_type', 'Demand type', 2, 'ops');")
    gate("G4 seed dictionary", seed.returncode == 0, f"exit={seed.returncode}")

    # AC2 — duplicate code under the same dictionary rejected at the DB layer.
    dup = psql_db(DB_NAME,
                  "INSERT INTO taxonomy_tag (org_id, site_id, dict_id, code, name, path, level) "
                  "SELECT org_id, site_id, id, 'hot_search', 'A', '/hot_search/', 1 FROM taxonomy_dict WHERE code='demand_type';\n"
                  "INSERT INTO taxonomy_tag (org_id, site_id, dict_id, code, name, path, level) "
                  "SELECT org_id, site_id, id, 'hot_search', 'B', '/hot_search/', 1 FROM taxonomy_dict WHERE code='demand_type';")
    gate("G5 duplicate code same dict rejected",
         dup.returncode != 0, f"exit={dup.returncode} (nonzero expected)")

    # AC3 — level beyond max_depth rejected at the DB layer (trigger).
    deep = psql_db(DB_NAME,
                   "INSERT INTO taxonomy_tag (org_id, site_id, dict_id, code, name, path, level) "
                   "SELECT org_id, site_id, id, 'deep', 'D', '/deep/', 5 FROM taxonomy_dict WHERE code='demand_type';")
    gate("G6 level>max_depth rejected by DB trigger",
         deep.returncode != 0, f"exit={deep.returncode} (nonzero expected)")

    # Full test suite on the same server (conftest provisions its own database).
    r7 = run([PY, "-m", "pytest", "-q"], env)
    tail = (r7.stdout or "").strip().splitlines()[-1:] or [""]
    gate("G7 pytest suite", r7.returncode == 0 and "passed" in tail[0], tail[0])

    r = psql_admin(f'DROP DATABASE IF EXISTS "{DB_NAME}"')
    if r.returncode != 0:
        print("WARN: cleanup drop failed:", (r.stderr or "").strip())

    print("=" * 60)
    ok_all = True
    for name, ok, detail in results:
        ok_all = ok_all and ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {detail}")
    print("=" * 60)
    print("ALL GATES:", "PASS" if ok_all else "FAIL")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
