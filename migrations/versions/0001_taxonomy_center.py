"""taxonomy_dict / taxonomy_tag / taxonomy_tag_history

Revision ID: 0001
Revises:
Create Date: 2026-12-04
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None

OUR_TABLES = ("taxonomy_dict", "taxonomy_tag", "taxonomy_tag_history")

DEPTH_TRIGGER_FN = """
CREATE OR REPLACE FUNCTION taxonomy_tag_enforce_depth() RETURNS trigger AS $fn$
DECLARE
    v_max_depth integer;
BEGIN
    SELECT d.max_depth INTO v_max_depth FROM taxonomy_dict d WHERE d.id = NEW.dict_id;
    IF v_max_depth IS NULL THEN
        RAISE EXCEPTION 'dictionary % not found for tag %', NEW.dict_id, NEW.id;
    END IF;
    IF NEW.level > v_max_depth THEN
        RAISE EXCEPTION 'level % exceeds dictionary max_depth %', NEW.level, v_max_depth;
    END IF;
    RETURN NEW;
END $fn$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    bind = op.get_bind()

    op.create_table(
        "taxonomy_dict",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("allow_multi", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("max_depth", sa.Integer(), nullable=False),
        sa.Column("owner_role", sa.String(64), nullable=False),
        sa.UniqueConstraint("code", name="ux_taxonomy_dict_code"),
    )
    op.create_index("ix_taxonomy_dict_org_id", "taxonomy_dict", ["org_id"])
    op.create_index("ix_taxonomy_dict_site_id", "taxonomy_dict", ["site_id"])
    op.create_index("ix_taxonomy_dict_deleted_at", "taxonomy_dict", ["deleted_at"])

    op.create_table(
        "taxonomy_tag",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dict_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("taxonomy_dict.id"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("taxonomy_tag.id", use_alter=True,
                                name="fk_taxonomy_tag_parent_id"), nullable=True),
        sa.Column("path", sa.String(1024), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("aliases", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'[]'::jsonb")),
        sa.Column("definition", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("merged_into_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("taxonomy_tag.id", use_alter=True,
                                name="fk_taxonomy_tag_merged_into_id"), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.CheckConstraint("status IN ('draft', 'pending_review', 'active', 'deprecated', 'merged')",
                           name="ck_taxonomy_tag_status"),
        sa.CheckConstraint("level >= 1", name="ck_taxonomy_tag_level_positive"),
    )
    # Live uniqueness: code unique within the same dictionary while not soft-deleted.
    op.create_index(
        "ux_taxonomy_tag_dict_code_live", "taxonomy_tag", ["dict_id", "code"],
        unique=True, postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_taxonomy_tag_dict_id", "taxonomy_tag", ["dict_id"])
    op.create_index("ix_taxonomy_tag_org_id", "taxonomy_tag", ["org_id"])
    op.create_index("ix_taxonomy_tag_site_id", "taxonomy_tag", ["site_id"])
    op.create_index("ix_taxonomy_tag_deleted_at", "taxonomy_tag", ["deleted_at"])
    op.create_index("ix_taxonomy_tag_parent_id", "taxonomy_tag", ["parent_id"])

    op.create_table(
        "taxonomy_tag_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tag_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("taxonomy_tag.id"), nullable=False),
        sa.Column("change_type", sa.String(32), nullable=False),
        sa.Column("old_state", postgresql.JSONB(), nullable=True),
        sa.Column("new_state", postgresql.JSONB(), nullable=True),
    )
    op.create_index("ix_taxonomy_tag_history_tag_id", "taxonomy_tag_history", ["tag_id"])
    op.create_index("ix_taxonomy_tag_history_org_id", "taxonomy_tag_history", ["org_id"])
    op.create_index("ix_taxonomy_tag_history_site_id", "taxonomy_tag_history", ["site_id"])
    op.create_index("ix_taxonomy_tag_history_deleted_at", "taxonomy_tag_history", ["deleted_at"])

    # Second line of defense for depth: DB-level trigger for writes that
    # bypass the service layer.
    bind.execute(sa.text(DEPTH_TRIGGER_FN))
    op.execute(
        "CREATE TRIGGER trg_taxonomy_tag_depth "
        "BEFORE INSERT OR UPDATE OF dict_id, level ON taxonomy_tag "
        "FOR EACH ROW EXECUTE FUNCTION taxonomy_tag_enforce_depth()"
    )


def downgrade() -> None:
    bind = op.get_bind()

    # Escape hatch: refuse to drop tables that sibling tickets' tables still
    # reference via foreign keys, so a downgrade cannot orphan their data.
    rows = bind.execute(sa.text(
        "SELECT c.conname, src.relname AS src_table "
        "FROM pg_constraint c "
        "JOIN pg_class src ON src.oid = c.conrelid "
        "JOIN pg_class dst ON dst.oid = c.confrelid "
        "WHERE c.contype = 'f' "
        "AND dst.relname IN ('taxonomy_dict', 'taxonomy_tag', 'taxonomy_tag_history') "
        "AND src.relname NOT IN ('taxonomy_dict', 'taxonomy_tag', 'taxonomy_tag_history')"
    )).fetchall()
    if rows:
        raise RuntimeError(
            "cannot downgrade: external foreign keys reference taxonomy tables: "
            + ", ".join(f"{r.src_table}.{r.conname}" for r in rows)
        )

    op.execute("DROP TRIGGER IF EXISTS trg_taxonomy_tag_depth ON taxonomy_tag")
    op.execute("DROP FUNCTION IF EXISTS taxonomy_tag_enforce_depth()")
    op.drop_index("ix_taxonomy_tag_history_deleted_at", table_name="taxonomy_tag_history")
    op.drop_index("ix_taxonomy_tag_history_site_id", table_name="taxonomy_tag_history")
    op.drop_index("ix_taxonomy_tag_history_org_id", table_name="taxonomy_tag_history")
    op.drop_index("ix_taxonomy_tag_history_tag_id", table_name="taxonomy_tag_history")
    op.drop_table("taxonomy_tag_history")
    op.drop_index("ix_taxonomy_tag_parent_id", table_name="taxonomy_tag")
    op.drop_index("ix_taxonomy_tag_deleted_at", table_name="taxonomy_tag")
    op.drop_index("ix_taxonomy_tag_site_id", table_name="taxonomy_tag")
    op.drop_index("ix_taxonomy_tag_org_id", table_name="taxonomy_tag")
    op.drop_index("ix_taxonomy_tag_dict_id", table_name="taxonomy_tag")
    op.drop_index("ux_taxonomy_tag_dict_code_live", table_name="taxonomy_tag")
    op.drop_table("taxonomy_tag")
    op.drop_index("ix_taxonomy_dict_deleted_at", table_name="taxonomy_dict")
    op.drop_index("ix_taxonomy_dict_site_id", table_name="taxonomy_dict")
    op.drop_index("ix_taxonomy_dict_org_id", table_name="taxonomy_dict")
    op.drop_table("taxonomy_dict")
