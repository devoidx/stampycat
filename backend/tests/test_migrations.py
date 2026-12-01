"""Migration tests.

The legacy-adoption test mirrors a real upgrade: a database built by the old create_all code,
with data in it, must be adopted at the baseline revision without losing anything.

Set PG_TEST_URL (e.g. postgresql+psycopg://postgres@/test?host=/tmp/pg&port=5433) to also run the
tests against Postgres; each test gets a fresh database.
"""

import os
import tempfile
import uuid

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from app.db import Base
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.migrate import ALEMBIC_INI, BASELINE, run_migrations
from app import models  # noqa: F401

HEAD = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
EXPECTED = {"albums", "catalogue_entries", "items", "images", "candidates", "alembic_version"}


def _sqlite_engine():
    return create_engine(f"sqlite:///{tempfile.mkdtemp()}/m.db")


def _pg_engine():
    base = os.environ.get("PG_TEST_URL")
    if not base:
        pytest.skip("PG_TEST_URL not set")
    name = f"t_{uuid.uuid4().hex[:8]}"
    admin = create_engine(make_url(base).set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    return create_engine(make_url(base).set(database=name))


ENGINES = [pytest.param(_sqlite_engine, id="sqlite"), pytest.param(_pg_engine, id="postgres")]


def _create_baseline_schema(engine):
    """The schema exactly as revision 0001 defines it, without an alembic_version table."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    import importlib.util

    path = next((ALEMBIC_INI.parent / "migrations" / "versions").glob("0001_*.py"))
    spec = importlib.util.spec_from_file_location("baseline_0001", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        mod.upgrade()  # the migration's `op.` calls run against this connection


def _version(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


@pytest.mark.parametrize("make_engine", ENGINES)
def test_fresh_database(make_engine):
    engine = make_engine()
    run_migrations(engine)
    assert EXPECTED <= set(inspect(engine).get_table_names())
    assert _version(engine) == HEAD
    run_migrations(engine)  # idempotent
    assert _version(engine) == HEAD


@pytest.mark.parametrize("make_engine", ENGINES)
def test_adopts_legacy_create_all_database(make_engine):
    engine = make_engine()
    # How databases were built before migrations: the baseline (0001) schema via create_all.
    # Build it from the 0001 migration's tables rather than today's models, which have moved on.
    _create_baseline_schema(engine)
    with engine.begin() as c:
        c.execute(text("INSERT INTO albums (name, description) VALUES ('GB', '')"))
        c.execute(text(
            "INSERT INTO items (kind, status, country, title, denomination, catalogue_refs, condition, "
            "cancel_notes, quantity, notes, acquired_from, value_currency, value_source, error) "
            "VALUES ('stamp', 'confirmed', 'Great Britain', 'Landscapes 4d Sussex', '4d', '{}', 'used', "
            "'', 1, '', '', 'GBP', 'manual', '')"
        ))
    assert "alembic_version" not in inspect(engine).get_table_names()

    run_migrations(engine)

    assert _version(engine) == HEAD  # stamped at baseline, then upgraded through later migrations
    with engine.connect() as c:
        assert c.execute(text("SELECT title FROM items")).scalar_one() == "Landscapes 4d Sussex"
        assert c.execute(text("SELECT field_sources FROM items")).scalar_one() in ({}, "{}")
        assert c.execute(text("SELECT count(*) FROM albums")).scalar_one() == 1


@pytest.mark.parametrize("make_engine", ENGINES)
def test_refuses_partial_legacy_database(make_engine):
    engine = make_engine()
    with engine.begin() as c:
        c.execute(text("CREATE TABLE albums (id INTEGER PRIMARY KEY)"))
    with pytest.raises(RuntimeError, match="refusing to guess"):
        run_migrations(engine)


def test_models_match_migrations():
    """Fails if someone changes models.py without adding a migration."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    engine = _sqlite_engine()
    run_migrations(engine)
    with engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c), Base.metadata)
    assert diff == [], f"models.py and migrations differ; add a migration: {diff}"
