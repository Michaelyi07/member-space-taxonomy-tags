# Verification log — real commands and raw output

All commands below were executed on the verification machine and outputs are
pasted verbatim. Data used is fictional (generated UUIDs / demo codes).

## Environment

| Item | Value |
|---|---|
| OS | Windows 10 (MINGW64_NT-10.0-19045) |
| Python | 3.13.14 (project venv) |
| SQLAlchemy | 2.0.58 |
| Alembic | 1.20.1 |
| psycopg2 | 2.9.13 |
| pytest | 9.2.0 |
| PostgreSQL | 16.9 (`SELECT version()` → `PostgreSQL 16.9, compiled by Visual C++ build 1943, 64-bit`) |
| Server | port 5433 (local PG16 instance started with pg_ctl) |
| Date | 2026-12-04 12:30-12:36 local |

## AC1 — alembic upgrade head / downgrade -1 both succeed

Fresh database `taxonomy_cli_check`, then three CLI runs; every step exit 0:

```
$ python -m alembic upgrade head
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
INFO  [alembic.runtime.migration] Running upgrade  -> 0001, taxonomy_dict / taxonomy_tag / taxonomy_tag_history
$ python -m alembic downgrade -1
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
INFO  [alembic.runtime.migration] Running downgrade 0001 -> , taxonomy_dict / taxonomy_tag / taxonomy_tag_history
$ python -m alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade  -> 0001, taxonomy_dict / taxonomy_tag / taxonomy_tag_history
$ python -m alembic current
0001 (head)
```

## AC2 — duplicate code insertion under the same dictionary fails

Raw SQL (bypassing the service layer) — second identical insert rejected by the
partial unique index:

```
$ psql -d taxonomy_gates -v ON_ERROR_STOP=1 -c "<first insert code=hot_search>"
INSERT 0 1
$ psql -d taxonomy_gates -v ON_ERROR_STOP=1 -c "<second insert code=hot_search>"
ERROR:  duplicate key value violates unique constraint "ux_taxonomy_tag_dict_code_live"
DETAIL:  Key (dict_id, code)=(...uuid..., hot_search) already exists.
```

(The exact gate run is automated: `python verify_gates.py` G5, exit 1 expected and observed.)

## AC3 — saving with level exceeding max_depth fails

Raw SQL insert with level 5 into a dict with max_depth 2, rejected by the DB
trigger (second line of defense):

```
ERROR:  level 5 exceeds dictionary max_depth 2
CONTEXT:  PL/pgSQL function taxonomy_tag_enforce_depth() line 11 at RAISE
```

(Gate G6, exit 1 expected and observed. Service-layer rejections are asserted
in `tests/test_depth.py`.)

## psql table-structure evidence (conventions, partial index, CHECKs, trigger)

```
$ psql -d taxonomy_cli_check -c "\d+ taxonomy_tag"
Indexes:
    "taxonomy_tag_pkey" PRIMARY KEY, btree (id)
    ...
    "ux_taxonomy_tag_dict_code_live" UNIQUE, btree (dict_id, code) WHERE deleted_at IS NULL
Check constraints:
    "ck_taxonomy_tag_level_positive" CHECK (level >= 1)
    "ck_taxonomy_tag_status" CHECK (status::text = ANY (ARRAY['draft'::character varying, 'pending_review'::character varying, 'active'::character varying, 'deprecated'::character varying, 'merged'::character varying]::text[]))
Triggers:
    trg_taxonomy_tag_depth BEFORE INSERT OR UPDATE OF dict_id, level ON taxonomy_tag FOR EACH ROW EXECUTE FUNCTION taxonomy_tag_enforce_depth()
```

All three tables show the convention columns
(`id, org_id, site_id, created_at, created_by, updated_at, deleted_at`) as
`uuid NOT NULL` / `timestamp with time zone` columns with the documented
defaults (see README table-structure section; full table output available by
running the same command after `alembic upgrade head`).

## Full test suite (pytest on PostgreSQL 16.9)

```
$ python -m pytest -v
tests/test_depth.py::test_insert_beyond_max_depth_rejected PASSED        [  5%]
tests/test_depth.py::test_depth_at_max_boundary_accepted PASSED          [ 11%]
tests/test_depth.py::test_raw_sql_insert_beyond_max_depth_rejected_by_db PASSED [ 16%]
tests/test_depth.py::test_reparent_beyond_max_depth_rejected PASSED      [ 22%]
tests/test_depth.py::test_reparent_within_depth_rewrites_subtree PASSED  [ 27%]
tests/test_depth.py::test_reparent_under_own_descendant_rejected PASSED  [ 33%]
tests/test_depth.py::test_reparent_cross_dictionary_rejected PASSED      [ 38%]
tests/test_depth.py::test_path_length_guard PASSED                       [ 44%]
tests/test_depth.py::test_shrink_max_depth_rejected PASSED               [ 50%]
tests/test_migration.py::test_upgrade_downgrade_minus_one_upgrade PASSED [ 55%]
tests/test_schema.py::test_convention_columns_on_every_table PASSED      [ 61%]
tests/test_schema.py::test_dict_columns PASSED                           [ 66%]
tests/test_schema.py::test_tag_columns_and_status_check PASSED           [ 72%]
tests/test_schema.py::test_partial_unique_index_shape PASSED             [ 77%]
tests/test_schema.py::test_dict_code_globally_unique PASSED              [ 83%]
tests/test_uniqueness.py::test_duplicate_code_same_dict_rejected PASSED  [ 88%]
tests/test_uniqueness.py::test_same_code_in_different_dict_succeeds PASSED [ 94%]
tests/test_uniqueness.py::test_code_reusable_after_soft_delete PASSED    [100%]
============================= 18 passed in 11.17s =============================
```

## Mechanical acceptance gates

```
$ python verify_gates.py
[PASS] G1 alembic upgrade head        exit=0
[PASS] G2 alembic downgrade -1        exit=0
[PASS] G3 alembic upgrade head (again) exit=0
[PASS] G4 seed dictionary             exit=0
[PASS] G5 duplicate code same dict rejected  exit=1 (nonzero expected)
[PASS] G6 level>max_depth rejected by DB trigger  exit=1 (nonzero expected)
[PASS] G7 pytest suite                18 passed in 12.72s
ALL GATES: PASS
```
