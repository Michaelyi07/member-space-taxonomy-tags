"""SQLAlchemy 2 typed models for the Dictionary & Tag Center.

Tables:
  - taxonomy_dict        dictionary (industry, demand type, capability supply type, ...)
  - taxonomy_tag         tag; hierarchical within its dictionary
  - taxonomy_tag_history append-only change history

Unified conventions: every business table carries id (UUID), org_id, site_id,
created_at, created_by, updated_at, deleted_at (soft delete).

Status vocabulary (exact order names): draft / pending_review / active /
deprecated / merged.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func

# Exact status literals from the ticket, used verbatim in code, migration and tests.
TAG_STATUSES = ("draft", "pending_review", "active", "deprecated", "merged")


class Base(DeclarativeBase):
    pass


class ConventionMixin:
    """Unified per-ticket columns shared by every business table."""

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)


class TaxonomyDict(ConventionMixin, Base):
    """A dictionary such as industry / demand type / capability supply type."""

    __tablename__ = "taxonomy_dict"

    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    allow_multi: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    max_depth: Mapped[int] = mapped_column(Integer, nullable=False)
    owner_role: Mapped[str] = mapped_column(String(64), nullable=False)


class TaxonomyTag(ConventionMixin, Base):
    """A tag belonging to a dictionary; hierarchy depth capped by dict.max_depth."""

    __tablename__ = "taxonomy_tag"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'active', 'deprecated', 'merged')",
            name="ck_taxonomy_tag_status",
        ),
        CheckConstraint("level >= 1", name="ck_taxonomy_tag_level_positive"),
        # Live uniqueness of code within the same dictionary; soft-deleted rows
        # (deleted_at IS NOT NULL) are excluded so their codes can be reused.
        Index(
            "ux_taxonomy_tag_dict_code_live",
            "dict_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    dict_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("taxonomy_dict.id"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("taxonomy_tag.id", use_alter=True), nullable=True
    )
    # Materialized path, trailing-slash delimited: root = "/code/", child = "/root/code/".
    # The trailing slash makes subtree prefix matching unambiguous.
    path: Mapped[str] = mapped_column(String(1024), nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False)  # root = 1
    aliases: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="draft")
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("taxonomy_tag.id", use_alter=True), nullable=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))


class TaxonomyTagHistory(ConventionMixin, Base):
    """Append-only change history for tags."""

    __tablename__ = "taxonomy_tag_history"

    tag_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("taxonomy_tag.id"), nullable=False, index=True
    )
    change_type: Mapped[str] = mapped_column(String(32), nullable=False)
    old_state: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    new_state: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
