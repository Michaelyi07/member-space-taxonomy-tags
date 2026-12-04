"""Test fixtures: provision a fresh PostgreSQL database, run the real
Alembic migration (upgrade head), and clean rows between tests.

Environment:
  TEST_DATABASE_URL — URL of the test database (must exist on the server as a
  connectable server; the database itself is dropped/recreated per run).
  Default: postgresql+psycopg2://postgres@127.0.0.1:5433/taxonomy_center_test
"""
from __future__ import annotations

import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _test_url() -> str:
    return os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+psycopg2://postgres@127.0.0.1:5433/taxonomy_center_test",
    )


@pytest.fixture(scope="session")
def db_url() -> str:
    url = _test_url()
    admin_url = str(make_url(url).set(database="postgres"))
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", future=True)
    dbname = make_url(url).database
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}"'))
        conn.execute(text(f'CREATE DATABASE "{dbname}"'))
    admin.dispose()
    return url


@pytest.fixture(scope="session")
def alembic_cfg() -> Config:
    cfg = Config(os.path.join(BASE_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BASE_DIR, "migrations"))
    return cfg


@pytest.fixture(scope="session")
def migrated_engine(db_url: str, alembic_cfg: Config):
    os.environ["DATABASE_URL"] = db_url
    command.upgrade(alembic_cfg, "head")
    engine = create_engine(db_url, future=True)
    yield engine
    engine.dispose()
    command.downgrade(alembic_cfg, "base")


@pytest.fixture()
def clean_db(migrated_engine):
    """Yield nothing; truncate every table after each test so tests commit freely."""
    yield
    with migrated_engine.begin() as conn:
        conn.execute(text("TRUNCATE taxonomy_tag_history, taxonomy_tag, taxonomy_dict CASCADE"))
