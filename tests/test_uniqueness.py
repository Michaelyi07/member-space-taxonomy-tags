"""AC2: duplicate code insertion under the same dictionary fails.
Also covers the reverse cases promised in the proposal: the same code in a
different dictionary succeeds, and a code is reusable after soft delete."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from taxonomy_center.models import TaxonomyDict, TaxonomyTag
from taxonomy_center.service import create_tag, soft_delete_tag


def _dict(session, code="demand_type", max_depth=4):
    d = TaxonomyDict(
        org_id=uuid.uuid4(), site_id=uuid.uuid4(), code=code, name=code,
        max_depth=max_depth, owner_role="ops",
    )
    session.add(d)
    session.flush()
    return d


def test_duplicate_code_same_dict_rejected(clean_db, migrated_engine):
    from sqlalchemy.orm import Session

    with Session(migrated_engine) as s:
        d = _dict(s)
        create_tag(s, dict_=d, code="hot_search", name="Hot search",
                   org_id=d.org_id, site_id=d.site_id)
        s.commit()

        # Raw SQL insert bypasses the service layer entirely: the duplicate is
        # rejected by the database's partial unique index, not by app code.
        with pytest.raises(IntegrityError):
            s.execute(
                text(
                    "INSERT INTO taxonomy_tag (org_id, site_id, dict_id, code, name, path, level) "
                    "VALUES (:org, :site, :dict_id, 'hot_search', 'Dup', '/hot_search/', 1)"
                ),
                {"org": d.org_id, "site": d.site_id, "dict_id": d.id},
            )
            s.commit()
        s.rollback()


def test_same_code_in_different_dict_succeeds(clean_db, migrated_engine):
    from sqlalchemy.orm import Session

    with Session(migrated_engine) as s:
        d1 = _dict(s, code="demand_type")
        d2 = _dict(s, code="capability_supply")
        create_tag(s, dict_=d1, code="hot_search", name="A",
                   org_id=d1.org_id, site_id=d1.site_id)
        t2 = create_tag(s, dict_=d2, code="hot_search", name="B",
                        org_id=d2.org_id, site_id=d2.site_id)
        s.commit()
        assert t2.code == "hot_search"


def test_code_reusable_after_soft_delete(clean_db, migrated_engine):
    from sqlalchemy.orm import Session

    with Session(migrated_engine) as s:
        d = _dict(s)
        tag = create_tag(s, dict_=d, code="hot_search", name="A",
                         org_id=d.org_id, site_id=d.site_id)
        s.commit()
        soft_delete_tag(s, tag)
        s.commit()
        assert tag.deleted_at is not None

        recreated = create_tag(s, dict_=d, code="hot_search", name="A2",
                               org_id=d.org_id, site_id=d.site_id)
        s.commit()
        assert recreated.id != tag.id
