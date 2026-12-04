"""AC3: saving a tag whose level exceeds the dictionary's max_depth fails.

Covers: service insert, service reparent, the DB trigger for raw writes that
bypass the service, the depth == max_depth boundary acceptance, and the
max_depth shrink guard."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from taxonomy_center.errors import (
    TaxonomyError,
    DepthLimitExceeded,
    DictMaxDepthShrinkError,
    InvalidReparent,
)
from taxonomy_center.models import TaxonomyDict, TaxonomyTag
from taxonomy_center.service import (
    create_tag,
    reparent_tag,
    update_dict_max_depth,
)


def _dict(session, code="demand_type", max_depth=3):
    d = TaxonomyDict(
        org_id=uuid.uuid4(), site_id=uuid.uuid4(), code=code, name=code,
        max_depth=max_depth, owner_role="ops",
    )
    session.add(d)
    session.flush()
    return d


def test_insert_beyond_max_depth_rejected(clean_db, migrated_engine):
    with Session(migrated_engine) as s:
        d = _dict(s, max_depth=2)
        root = create_tag(s, dict_=d, code="search", name="Search",
                          org_id=d.org_id, site_id=d.site_id)
        child = create_tag(s, dict_=d, code="hot", name="Hot", parent=root,
                           org_id=d.org_id, site_id=d.site_id)
        assert (root.level, child.level) == (1, 2)
        with pytest.raises(DepthLimitExceeded):
            create_tag(s, dict_=d, code="sub", name="Sub", parent=child,
                       org_id=d.org_id, site_id=d.site_id)
        s.rollback()


def test_depth_at_max_boundary_accepted(clean_db, migrated_engine):
    with Session(migrated_engine) as s:
        d = _dict(s, max_depth=3)
        root = create_tag(s, dict_=d, code="search", name="Search",
                          org_id=d.org_id, site_id=d.site_id)
        child = create_tag(s, dict_=d, code="hot", name="Hot", parent=root,
                           org_id=d.org_id, site_id=d.site_id)
        grand = create_tag(s, dict_=d, code="instant", name="Instant", parent=child,
                           org_id=d.org_id, site_id=d.site_id)
        s.commit()
        assert grand.level == 3 == d.max_depth
        assert grand.path == "/search/hot/instant/"


def test_raw_sql_insert_beyond_max_depth_rejected_by_db(clean_db, migrated_engine):
    """Writes bypassing the service are still stopped by the DB trigger."""
    with Session(migrated_engine) as s:
        d = _dict(s, max_depth=2)
        s.commit()
        with pytest.raises(Exception) as excinfo:
            s.execute(
                text(
                    "INSERT INTO taxonomy_tag (org_id, site_id, dict_id, code, name, path, level) "
                    "VALUES (:org, :site, :dict_id, 'deep', 'Deep', '/deep/', 5)"
                ),
                {"org": d.org_id, "site": d.site_id, "dict_id": d.id},
            )
        assert "max_depth" in str(excinfo.value)
        s.rollback()


def test_reparent_beyond_max_depth_rejected(clean_db, migrated_engine):
    with Session(migrated_engine) as s:
        d = _dict(s, max_depth=3)
        root_a = create_tag(s, dict_=d, code="a", name="A", org_id=d.org_id, site_id=d.site_id)
        child_a = create_tag(s, dict_=d, code="a1", name="A1", parent=root_a,
                             org_id=d.org_id, site_id=d.site_id)
        grand_a = create_tag(s, dict_=d, code="a11", name="A11", parent=child_a,
                             org_id=d.org_id, site_id=d.site_id)
        root_b = create_tag(s, dict_=d, code="b", name="B", org_id=d.org_id, site_id=d.site_id)
        child_b = create_tag(s, dict_=d, code="b1", name="B1", parent=root_b,
                             org_id=d.org_id, site_id=d.site_id)
        s.commit()

        # Moving a1 (with its level-3 child) under b1 would make a11 level 4 > 3.
        with pytest.raises(DepthLimitExceeded):
            reparent_tag(s, child_a, child_b)
        s.rollback()


def test_reparent_within_depth_rewrites_subtree(clean_db, migrated_engine):
    with Session(migrated_engine) as s:
        d = _dict(s, max_depth=4)
        root_a = create_tag(s, dict_=d, code="a", name="A", org_id=d.org_id, site_id=d.site_id)
        child_a = create_tag(s, dict_=d, code="a1", name="A1", parent=root_a,
                             org_id=d.org_id, site_id=d.site_id)
        grand_a = create_tag(s, dict_=d, code="a11", name="A11", parent=child_a,
                             org_id=d.org_id, site_id=d.site_id)
        root_b = create_tag(s, dict_=d, code="b", name="B", org_id=d.org_id, site_id=d.site_id)
        s.commit()

        reparent_tag(s, child_a, root_b)
        s.commit()
        assert child_a.path == "/b/a1/"
        assert child_a.level == 2
        s.refresh(grand_a)
        assert grand_a.path == "/b/a1/a11/"
        assert grand_a.level == 3


def test_reparent_under_own_descendant_rejected(clean_db, migrated_engine):
    with Session(migrated_engine) as s:
        d = _dict(s, max_depth=5)
        root = create_tag(s, dict_=d, code="a", name="A", org_id=d.org_id, site_id=d.site_id)
        child = create_tag(s, dict_=d, code="a1", name="A1", parent=root,
                           org_id=d.org_id, site_id=d.site_id)
        s.commit()
        with pytest.raises(InvalidReparent):
            reparent_tag(s, root, child)
        s.rollback()


def test_reparent_cross_dictionary_rejected(clean_db, migrated_engine):
    """Moving a tag under a parent from a different dictionary is refused."""
    with Session(migrated_engine) as s:
        d1 = _dict(s, code="demand_type", max_depth=4)
        d2 = _dict(s, code="capability_supply", max_depth=4)
        tag_a = create_tag(s, dict_=d1, code="a", name="A", org_id=d1.org_id, site_id=d1.site_id)
        tag_b = create_tag(s, dict_=d2, code="b", name="B", org_id=d2.org_id, site_id=d2.site_id)
        s.commit()
        with pytest.raises(InvalidReparent):
            reparent_tag(s, tag_a, tag_b)
        s.rollback()


def test_path_length_guard(clean_db, migrated_engine):
    """A path longer than taxonomy_tag.path's varchar(1024) is refused by the
    service before reaching the database."""
    with Session(migrated_engine) as s:
        d = _dict(s, max_depth=20)
        prefix = "c" * 62
        tag = create_tag(s, dict_=d, code=prefix + "00", name="Root",
                         org_id=d.org_id, site_id=d.site_id)
        s.commit()
        # Each segment is 64 chars + slashes: level 16 reaches path length
        # 16*65 = 1040 > 1024, refused by the service before the DB.
        parent = tag
        with pytest.raises(TaxonomyError):
            for i in range(1, 16):
                parent = create_tag(s, dict_=d, code=f"{prefix}{i:02d}", name="Deep",
                                    parent=parent, org_id=d.org_id, site_id=d.site_id)
        s.rollback()


def test_shrink_max_depth_rejected(clean_db, migrated_engine):
    with Session(migrated_engine) as s:
        d = _dict(s, max_depth=3)
        root = create_tag(s, dict_=d, code="a", name="A", org_id=d.org_id, site_id=d.site_id)
        child = create_tag(s, dict_=d, code="a1", name="A1", parent=root,
                           org_id=d.org_id, site_id=d.site_id)
        grand = create_tag(s, dict_=d, code="a11", name="A11", parent=child,
                           org_id=d.org_id, site_id=d.site_id)
        s.commit()

        with pytest.raises(DictMaxDepthShrinkError):
            update_dict_max_depth(s, d, 2)
        # Raising or keeping is allowed.
        update_dict_max_depth(s, d, 3)
        update_dict_max_depth(s, d, 5)
        s.commit()
