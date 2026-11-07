"""Versioned, transactional migrations (Alembic) with a backup before upgrading."""
from __future__ import annotations

import shutil
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def _config(db_path: Path) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


def current_revision(db_path: Path) -> str | None:
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        with engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()


def head_revision() -> str:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return ScriptDirectory.from_config(cfg).get_current_head()


def upgrade(db_path: Path | str) -> str:
    """Upgrade to head. Returns the resulting revision."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    head = head_revision()
    cur = current_revision(db_path) if db_path.exists() else None
    if cur != head:
        if cur is not None and db_path.exists():
            shutil.copy2(db_path, db_path.with_suffix(".sqlite.bak"))
        command.upgrade(_config(db_path), "head")
    return head
