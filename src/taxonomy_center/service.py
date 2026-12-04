"""Service layer: the two enforcement points required by the ticket.

1. Code uniqueness inside a dictionary is enforced at the DB layer by the
   partial unique index (soft-deleted rows excluded) — no app-layer check here,
   duplicates surface as IntegrityError from the database itself.
2. Hierarchy depth is checked here on insert and reparent by walking the
   parent chain; a DB trigger (see migration) is the second line of defense
   for writes that bypass this service.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .errors import (
    TaxonomyError,
    DepthLimitExceeded,
    DictMaxDepthShrinkError,
    InvalidReparent,
)
from .models import TaxonomyDict, TaxonomyTag, TaxonomyTagHistory


def _history(
    tag_id: uuid.UUID,
    change_type: str,
    old_state: dict | None,
    new_state: dict | None,
    created_by: uuid.UUID | None,
) -> TaxonomyTagHistory:
    return TaxonomyTagHistory(
        tag_id=tag_id,
        change_type=change_type,
        old_state=old_state,
        new_state=new_state,
        org_id=new_state["org_id"] if new_state else old_state["org_id"],
        site_id=new_state["site_id"] if new_state else old_state["site_id"],
        created_by=created_by,
    )


def _snapshot(tag: TaxonomyTag) -> dict:
    return {
        "org_id": str(tag.org_id),
        "site_id": str(tag.site_id),
        "id": str(tag.id),
        "code": tag.code,
        "name": tag.name,
        "parent_id": str(tag.parent_id) if tag.parent_id else None,
        "path": tag.path,
        "level": tag.level,
        "status": tag.status,
        "version": tag.version,
    }


PATH_MAX_LEN = 1024  # matches taxonomy_tag.path varchar(1024)


def _materialized_path(parent: TaxonomyTag | None, code: str) -> str:
    return f"{parent.path}{code}/" if parent else f"/{code}/"


def _check_path_len(path: str) -> None:
    if len(path) > PATH_MAX_LEN:
        raise TaxonomyError(
            f"materialized path exceeds {PATH_MAX_LEN} characters: {path[:60]}..."
        )


def create_tag(
    session: Session,
    *,
    dict_: TaxonomyDict,
    code: str,
    name: str,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    created_by: uuid.UUID | None = None,
    parent: TaxonomyTag | None = None,
    aliases: list | None = None,
    definition: str | None = None,
    sort_order: int = 0,
    status: str = "draft",
) -> TaxonomyTag:
    """Insert a tag. Level comes from the parent chain (root = 1).

    Raises DepthLimitExceeded when the resulting level exceeds the owning
    dictionary's max_depth.
    """
    level = 1 if parent is None else parent.level + 1
    if level > dict_.max_depth:
        raise DepthLimitExceeded(
            f"level {level} exceeds dictionary '{dict_.code}' max_depth {dict_.max_depth}"
        )
    path = _materialized_path(parent, code)
    _check_path_len(path)
    tag = TaxonomyTag(
        org_id=org_id,
        site_id=site_id,
        created_by=created_by,
        dict_id=dict_.id,
        code=code,
        name=name,
        parent_id=parent.id if parent else None,
        path=path,
        level=level,
        aliases=aliases or [],
        definition=definition,
        status=status,
    )
    session.add(tag)
    session.flush()  # populate tag.id before writing history
    session.add(
        _history(tag.id, "create", None, _snapshot(tag), created_by)
    )
    return tag


def reparent_tag(
    session: Session,
    tag: TaxonomyTag,
    new_parent: TaxonomyTag | None,
    *,
    updated_by: uuid.UUID | None = None,
) -> TaxonomyTag:
    """Move a tag (and its whole subtree) under a new parent.

    Recomputes level from the new parent chain and rewrites materialized paths
    of the subtree. Raises InvalidReparent when new_parent is inside the
    subtree being moved; DepthLimitExceeded when the move would push any node
    past the dictionary's max_depth.
    """
    if new_parent is not None:
        if new_parent.id == tag.id:
            raise InvalidReparent("a tag cannot be its own parent")
        if new_parent.dict_id != tag.dict_id:
            raise InvalidReparent("new_parent belongs to a different dictionary")
        if new_parent.path.startswith(tag.path):
            raise InvalidReparent(
                f"cannot move a tag under its own descendant (path {new_parent.path})"
            )

    dict_ = session.get(TaxonomyDict, tag.dict_id)
    new_level = 1 if new_parent is None else new_parent.level + 1
    delta = new_level - tag.level

    old_path = tag.path
    subtree = (
        session.execute(
            select(TaxonomyTag).where(
                # startswith escapes LIKE wildcards (codes may contain _ or %)
                TaxonomyTag.path.startswith(old_path),
                TaxonomyTag.id != tag.id,
            )
        )
        .scalars()
        .all()
    )
    deepest = max((t.level for t in subtree), default=tag.level)
    if deepest + delta > dict_.max_depth:
        raise DepthLimitExceeded(
            f"reparenting would push level {deepest + delta} past max_depth {dict_.max_depth}"
        )

    old_state = _snapshot(tag)
    new_path = _materialized_path(new_parent, tag.code)
    _check_path_len(new_path)
    tag.parent_id = new_parent.id if new_parent else None
    tag.level = new_level
    tag.path = new_path
    tag.version += 1
    for node in subtree:
        node.level += delta
        node.path = new_path + node.path[len(old_path):]
    session.add(
        _history(tag.id, "reparent", old_state, _snapshot(tag), updated_by)
    )
    return tag


def soft_delete_tag(
    session: Session, tag: TaxonomyTag, *, deleted_by: uuid.UUID | None = None
) -> TaxonomyTag:
    """Soft delete: stamp deleted_at; the live-code index frees the code."""
    old_state = _snapshot(tag)
    tag.deleted_at = datetime.now(timezone.utc)
    session.add(
        _history(tag.id, "soft_delete", old_state, _snapshot(tag), deleted_by)
    )
    return tag


def update_dict_max_depth(
    session: Session, dict_: TaxonomyDict, new_max_depth: int
) -> TaxonomyDict:
    """Lowering max_depth is refused when the existing tree is deeper,
    instead of orphaning rows that are suddenly out of bounds."""
    deepest = (
        session.execute(
            select(TaxonomyTag.level)
            .where(TaxonomyTag.dict_id == dict_.id, TaxonomyTag.deleted_at.is_(None))
            .order_by(TaxonomyTag.level.desc())
            .limit(1)
        )
        .scalar()
    )
    if deepest is not None and new_max_depth < deepest:
        raise DictMaxDepthShrinkError(
            f"cannot lower max_depth to {new_max_depth}: tree already has level {deepest}"
        )
    dict_.max_depth = new_max_depth
    return dict_
