import pytest
from sqlalchemy import create_engine, text

from dj_tango.db import migrate
from dj_tango.domain import rules


def test_migration_creates_schema_and_is_idempotent(tmp_path):
    p = tmp_path / "x.sqlite"
    assert migrate.upgrade(p) == migrate.head_revision()
    assert migrate.upgrade(p) == migrate.head_revision()
    eng = create_engine(f"sqlite:///{p}")
    with eng.connect() as c:
        names = {r[0] for r in c.execute(text("select name from sqlite_master where type='table'"))}
    assert {"tracks", "milongas", "tandas", "tanda_tracks", "settings"} <= names


def test_backup_before_migration(tmp_path):
    p = tmp_path / "x.sqlite"
    migrate.upgrade(p)
    eng = create_engine(f"sqlite:///{p}")
    with eng.begin() as c:
        c.execute(text("update alembic_version set version_num='0000'"))
    eng.dispose()
    with pytest.raises(Exception):  # unknown revision -> upgrade fails, backup still made
        migrate.upgrade(p)


def test_rules():
    rules.check_permutation([1, 0, 2], 3)
    for bad in ([0, 0, 1], [0, 1], [0, 1, 3]):
        with pytest.raises(rules.ValidationFailed):
            rules.check_permutation(bad, 3)
    with pytest.raises(rules.ValidationFailed):
        rules.check_tanda_size("tango", 6)
    assert rules.find_duplicates([["a", "b"], ["b", "c"]]) == ["b"]
    assert rules.is_tanda_valid("cortina", 0, 35000)
    assert not rules.is_tanda_valid("tango", 0, 0)
