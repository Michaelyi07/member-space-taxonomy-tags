# Dictionary & Tag Center: Data Model and Migration

Ticket S2-TAX-001 (Member Space Platform, Stage II - Data & Permissions Foundation).
Foundation data model of the Dictionary & Tag Center as an Alembic migration on
PostgreSQL 16: `taxonomy_dict` (dictionaries such as industry / demand type /
capability supply type), `taxonomy_tag` (hierarchical tags), and
`taxonomy_tag_history` (append-only change history).

All data fictional; no real personal or enterprise information; no client name.

## Rules enforced (ticket requirements)

1. **Code unique within the same dictionary** — partial unique index
   `ux_taxonomy_tag_dict_code_live (dict_id, code) WHERE deleted_at IS NULL`.
   Soft-deleted rows are excluded so their codes can be reused; duplicates are
   rejected by the database itself (IntegrityError), not only by app code.
2. **Hierarchy depth never exceeds the dictionary's max_depth** — the service
   layer (`service.create_tag` / `service.reparent_tag`) computes the level from
   the parent chain and refuses inserts/reparents past `max_depth`; a DB trigger
   `trg_taxonomy_tag_depth` (BEFORE INSERT OR UPDATE OF dict_id, level) is the
   second line of defense for writes that bypass the service. The boundary
   `depth == max_depth` is accepted.
3. **Downgrade safety** — `downgrade` refuses to run while tables from sibling
   tickets hold foreign keys to these tables (escape hatch documented below).

## Unified conventions (per ticket)

Every business table carries: `id` (UUID, server_default `gen_random_uuid()`),
`org_id`, `site_id`, `created_at`, `created_by`, `updated_at`, `deleted_at`
(soft delete). `taxonomy_tag.status` uses the exact vocabulary
`draft / pending_review / active / deprecated / merged`. Configuration and
secrets are read exclusively from environment variables (`DATABASE_URL`).
No third-party SDK that sends data overseas.

## Layout

```
alembic.ini
migrations/
  env.py                  reads DATABASE_URL (env-only configuration)
  script.py.mako
  versions/0001_taxonomy_center.py
src/taxonomy_center/
  models.py               SQLAlchemy 2 typed models (DeclarativeBase, Mapped)
  service.py              insert/reparent/soft-delete/depth-shrink logic
  errors.py               TaxonomyError, DepthLimitExceeded, ...
  db.py                   engine factory (DATABASE_URL)
tests/
  conftest.py             provisions a fresh test database, runs the real migration
  test_migration.py       AC1: upgrade head / downgrade -1 / upgrade head
  test_uniqueness.py      AC2: duplicate code rejected + reverse cases
  test_depth.py           AC3: depth cap + boundary + trigger + shrink guard
  test_schema.py          convention columns, CHECKs, partial index shape
```

## Table structures

### taxonomy_dict
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | gen_random_uuid() |
| org_id, site_id | uuid NOT NULL | multi-tenant columns |
| created_at | timestamptz NOT NULL | now() |
| created_by | uuid NULL | |
| updated_at | timestamptz NULL | |
| deleted_at | timestamptz NULL | soft delete |
| code | varchar(64) NOT NULL | globally unique |
| name | varchar(128) NOT NULL | |
| description | text NULL | |
| allow_multi | boolean NOT NULL | default false |
| max_depth | integer NOT NULL | hierarchy cap for this dictionary |
| owner_role | varchar(64) NOT NULL | |

### taxonomy_tag
| Column | Type | Notes |
|---|---|---|
| (convention columns) | | same as above |
| dict_id | uuid NOT NULL | FK → taxonomy_dict.id |
| code | varchar(64) NOT NULL | unique per dict while live (partial index) |
| name | varchar(128) NOT NULL | |
| parent_id | uuid NULL | self-FK |
| path | varchar(1024) NOT NULL | materialized path `/root/child/`, trailing slash |
| level | integer NOT NULL | root = 1; CHECK level >= 1; trigger caps at max_depth |
| aliases | jsonb NOT NULL | default `[]` |
| definition | text NULL | |
| status | varchar(20) NOT NULL | draft / pending_review / active / deprecated / merged |
| merged_into_id | uuid NULL | self-FK for the merged status |
| sort_order | integer NOT NULL | default 0 |
| version | integer NOT NULL | default 1 |

### taxonomy_tag_history
| Column | Type | Notes |
|---|---|---|
| (convention columns) | | same as above |
| tag_id | uuid NOT NULL | FK → taxonomy_tag.id |
| change_type | varchar(32) NOT NULL | create / reparent / soft_delete |
| old_state, new_state | jsonb NULL | snapshots |

ER sketch:

```
taxonomy_dict 1 ---- * taxonomy_tag 1 ---- * taxonomy_tag_history
                          |  (parent_id, merged_into_id: self-FKs)
                          +-- subtree paths share the /a/b/ prefix
```

## Design decisions (where the ticket was silent)

- `path` is a materialized text path with a **trailing slash** (`/search/hot/`):
  subtree membership is an unambiguous prefix match (`startswith`), fast for
  subtree reads and simple prefix rewrites on reparent.
- `level` starts at **1** for roots; `max_depth` is the maximum allowed level.
- `taxonomy_dict.code` is globally unique (dictionaries are system-level
  registers); tags are unique per dictionary via the partial index.
- The DB-side depth enforcement is a trigger rather than a CHECK constraint,
  because PostgreSQL CHECK constraints cannot reference other tables.
- History rows are written by the service layer on create / reparent /
  soft_delete with JSONB snapshots (`old_state` / `new_state`).
- Known limitation: `soft_delete_tag` stamps `deleted_at` on the target tag
  only; descendants are not cascaded. Cascading soft delete (and full tag CRUD)
  belongs to the sibling tag-CRUD ticket. Reparenting a tag under a parent from
  a different dictionary is refused (`InvalidReparent`).

## Integration points (S2-INFRA dependency, stubbed per ticket)

| Dependency | Stub in this repo | Swap point when S2-INFRA lands |
|---|---|---|
| Cloud PostgreSQL 16 instance | local PostgreSQL 16.9 via `DATABASE_URL` | same env var, managed instance URL |
| CI/CD pipeline | `pytest` run locally (see verification log) | run same command in pipeline |
| FastAPI app of sibling tickets | none (this ticket is model + migration only) | import `taxonomy_center.models` / run migrations |

## Running

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt  # Windows
# or: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

export DATABASE_URL=postgresql+psycopg2://user:password@host:5433/dbname
python -m alembic upgrade head
python -m alembic downgrade -1
```

## Testing

```bash
export TEST_DATABASE_URL=postgresql+psycopg2://postgres@127.0.0.1:5433/taxonomy_center_test
python -m pytest -v
```

`tests/conftest.py` drops/recreates the test database, runs the real Alembic
migration, truncates tables between tests, and downgrades to base at teardown.
The suite must run against PostgreSQL 16 (JSONB, partial indexes, plpgsql
trigger); SQLite is not supported by design.

## Verification

See `verification_log.md` for real command output on PostgreSQL 16.9.
