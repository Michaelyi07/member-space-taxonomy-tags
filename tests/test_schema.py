"""Schema-level checks: unified convention columns on all three tables,
the status CHECK, and the partial unique index attributes."""
from __future__ import annotations

from sqlalchemy import inspect

from taxonomy_center.models import TAG_STATUSES

CONVENTION_COLUMNS = {
    "id", "org_id", "site_id", "created_at", "created_by", "updated_at", "deleted_at",
}


def _columns(engine, table):
    return {c["name"] for c in inspect(engine).get_columns(table)}


def test_convention_columns_on_every_table(migrated_engine):
    for table in ("taxonomy_dict", "taxonomy_tag", "taxonomy_tag_history"):
        cols = _columns(migrated_engine, table)
        missing = CONVENTION_COLUMNS - cols
        assert not missing, f"{table} missing convention columns: {missing}"


def test_dict_columns(migrated_engine):
    cols = _columns(migrated_engine, "taxonomy_dict")
    assert {"code", "name", "description", "allow_multi", "max_depth", "owner_role"} <= cols


def test_tag_columns_and_status_check(migrated_engine):
    inspector = inspect(migrated_engine)
    cols = _columns(migrated_engine, "taxonomy_tag")
    assert {
        "dict_id", "code", "name", "parent_id", "path", "level", "aliases",
        "definition", "status", "merged_into_id", "sort_order", "version",
    } <= cols
    checks = inspector.get_check_constraints("taxonomy_tag")
    check_sql = " ".join(c["sqltext"] for c in checks)
    for status in TAG_STATUSES:
        assert status in check_sql, f"status literal '{status}' missing from CHECK"


def test_partial_unique_index_shape(migrated_engine):
    from sqlalchemy import text as t

    inspector = inspect(migrated_engine)
    indexes = {ix["name"]: ix for ix in inspector.get_indexes("taxonomy_tag")}
    ux = indexes["ux_taxonomy_tag_dict_code_live"]
    assert ux["unique"] is True
    assert ux["column_names"] == ["dict_id", "code"]
    with migrated_engine.connect() as conn:
        where = conn.execute(
            t("SELECT pg_get_expr(indpred, indrelid) FROM pg_index "
              "WHERE indexrelid = 'ux_taxonomy_tag_dict_code_live'::regclass")
        ).scalar()
        assert "deleted_at IS NULL" in where


def test_dict_code_globally_unique(migrated_engine):
    inspector = inspect(migrated_engine)
    uqs = [c["name"] for c in inspector.get_unique_constraints("taxonomy_dict")]
    assert any("code" in (c or "") for c in uqs)
