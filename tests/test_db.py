# SPDX-License-Identifier: AGPL-3.0-only

import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.exc import IntegrityError

from beepcorn.db import create_database_engine, migrate_database


def migration_config() -> Config:
    config = Config()
    config.set_main_option("script_location", "beepcorn:migrations")
    return config


def test_fresh_database_and_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "persistent data"
    data_dir.mkdir(mode=0o700)
    working_dir = tmp_path / "app"
    working_dir.mkdir()
    monkeypatch.setenv("BEEPCORN_DATA_DIR", str(data_dir))
    migration = [sys.executable, "-m", "beepcorn.db"]
    database = data_dir / "beepcorn.db"
    head = ScriptDirectory.from_config(migration_config()).get_current_head()

    subprocess.run(migration, cwd=working_dir, check=True, timeout=10)
    assert database.is_file()
    if sys.platform != "win32":
        assert stat.S_IMODE(database.stat().st_mode) == 0o600
    with closing(sqlite3.connect(database)) as connection, connection:
        assert connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchall() == [(head,)]
        connection.execute("CREATE TABLE test_data (value TEXT NOT NULL)")
        connection.execute("INSERT INTO test_data VALUES ('retained')")

    subprocess.run(migration, cwd=working_dir, check=True, timeout=10)
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT value FROM test_data").fetchall() == [
            ("retained",)
        ]
        assert connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchall() == [(head,)]
    assert list(working_dir.iterdir()) == []


def test_database_enforces_foreign_keys_on_new_connections(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "data")
    try:
        migrate_database(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
            connection.exec_driver_sql(
                "CREATE TABLE child (parent_id INTEGER REFERENCES parent (id))"
            )
        engine.dispose()

        with (
            pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"),
            engine.begin() as connection,
        ):
            connection.exec_driver_sql("INSERT INTO child VALUES (42)")
    finally:
        engine.dispose()


def test_database_upgrade_preserves_existing_rows(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "upgrade")
    config = migration_config()
    head = ScriptDirectory.from_config(config).get_current_head()
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0003")
            connection.exec_driver_sql(
                "INSERT INTO settings (name, value) VALUES (?, ?)",
                ("home_assistant_url", "https://ha.test/"),
            )
            connection.exec_driver_sql("UPDATE auth_state SET mode = 'disabled'")

        migrate_database(engine)

        with engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT name, value FROM settings"
            ).all() == [("home_assistant_url", "https://ha.test/")]
            assert (
                connection.exec_driver_sql("SELECT mode FROM auth_state").scalar_one()
                == "disabled"
            )
            assert connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).all() == [(head,)]
    finally:
        engine.dispose()


@pytest.mark.skipif(sys.platform == "win32", reason="requires POSIX file permissions")
def test_database_refuses_a_file_other_users_can_read(tmp_path: Path) -> None:
    database = tmp_path / "beepcorn.db"
    database.touch()
    database.chmod(0o644)

    with pytest.raises(PermissionError, match="Restrict the database file"):
        create_database_engine(tmp_path)

    assert stat.S_IMODE(database.stat().st_mode) == 0o644


@pytest.mark.skipif(sys.platform == "win32", reason="requires POSIX file permissions")
def test_database_refuses_a_directory_other_users_can_write(tmp_path: Path) -> None:
    directory = tmp_path / "shared"
    directory.mkdir()
    directory.chmod(0o777)

    with pytest.raises(PermissionError, match="data directory"):
        create_database_engine(directory)

    assert not (directory / "beepcorn.db").exists()


def test_ha_upgrade_leaves_new_roles_unassigned(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "roles")
    config = migration_config()
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0012")
            connection.exec_driver_sql(
                "INSERT INTO playback_destinations VALUES ('d','TV','media_player.tv',"
                "'media_player.tv','HDMI','media_player.box')"
            )
            connection.exec_driver_sql(
                "INSERT INTO readers VALUES ('r','Phone','scanner','playback','d','profile')"
            )
        migrate_database(engine)
        with engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT player_entity_id,remote_entity_id,plex_entity_id,scan_entity_id,"
                "apollo_verified,plex_profile_id FROM readers JOIN playback_destinations "
                "ON readers.destination_id=playback_destinations.id"
            ).one() == ("media_player.box", None, None, None, 0, "profile")
    finally:
        engine.dispose()
