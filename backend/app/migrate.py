"""Run database migrations at startup.

Databases created before Alembic was added (by Base.metadata.create_all) have all the tables but
no alembic_version table. Those are "adopted": stamped at the baseline revision without running it,
then upgraded normally. A brand-new empty database is simply upgraded from scratch.
"""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect

log = logging.getLogger(__name__)

BASELINE = "0001"
BASELINE_TABLES = {"albums", "catalogue_entries", "items", "images", "candidates"}
ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


def run_migrations(engine: Engine) -> None:
    with engine.begin() as conn:
        cfg = Config(str(ALEMBIC_INI))
        cfg.attributes["connection"] = conn
        tables = set(inspect(conn).get_table_names())

        if "alembic_version" not in tables and tables & BASELINE_TABLES:
            missing = BASELINE_TABLES - tables
            if missing:
                raise RuntimeError(
                    f"Database has some StampyCat tables but is missing {sorted(missing)} and has no "
                    "migration history; refusing to guess. Back it up and investigate before starting."
                )
            log.info("Adopting pre-migration database: stamping at baseline revision %s", BASELINE)
            command.stamp(cfg, BASELINE)

        command.upgrade(cfg, "head")
