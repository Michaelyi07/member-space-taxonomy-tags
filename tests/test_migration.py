"""AC1: alembic upgrade head and alembic downgrade -1 both succeed,
and a follow-up upgrade head succeeds again (idempotent round trip)."""
from __future__ import annotations

from alembic import command
from sqlalchemy import inspect, text


def test_upgrade_downgrade_minus_one_upgrade(db_url, alembic_cfg, migrated_engine):
    # Session fixture already ran "alembic upgrade head" on a fresh database.
    inspector = inspect(migrated_engine)
    assert set(inspector.get_table_names()) >= {
        "taxonomy_dict", "taxonomy_tag", "taxonomy_tag_history"
    }

    # alembic downgrade -1: exactly one revision back (to base here).
    command.downgrade(alembic_cfg, "-1")
    inspector = inspect(migrated_engine)
    assert not {"taxonomy_dict", "taxonomy_tag", "taxonomy_tag_history"} & set(
        inspector.get_table_names()
    )

    # alembic upgrade head again: tables come back cleanly.
    command.upgrade(alembic_cfg, "head")
    inspector = inspect(migrated_engine)
    assert set(inspector.get_table_names()) >= {
        "taxonomy_dict", "taxonomy_tag", "taxonomy_tag_history"
    }
    # Tables are usable after the round trip.
    with migrated_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO taxonomy_dict (org_id, site_id, code, name, max_depth, owner_role) "
                "VALUES (gen_random_uuid(), gen_random_uuid(), 'industry', 'Industry', 3, 'ops')"
            )
        )
