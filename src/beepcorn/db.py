# SPDX-License-Identifier: AGPL-3.0-only

import os
import stat
from pathlib import Path
from sqlite3 import Connection

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Engine, create_engine, event
from sqlalchemy.pool import ConnectionPoolEntry


def create_database_engine(data_dir: Path) -> Engine:
    data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = data_dir.resolve()
    if os.name == "posix" and directory.stat().st_mode & 0o022:
        raise PermissionError(
            "The data directory must not be group- or world-writable."
        )
    database = directory / "beepcorn.db"
    _prepare_database_file(database)
    url = URL.create("sqlite+pysqlite", database=str(database))
    engine = create_engine(
        url, connect_args={"autocommit": False}, hide_parameters=True
    )
    event.listen(engine, "connect", _enable_foreign_keys)
    return engine


def _prepare_database_file(database: Path) -> None:
    try:
        fd = os.open(database, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        mode = database.lstat().st_mode
        if not stat.S_ISREG(mode):
            raise OSError("The database path must be a regular file.")
        if os.name == "posix" and mode & 0o077:
            raise PermissionError(
                "Restrict the database file to its owner (chmod 600)."
            )
    else:
        os.close(fd)


def _enable_foreign_keys(connection: Connection, _: ConnectionPoolEntry) -> None:
    # SQLite only changes this setting outside a transaction.
    previous_autocommit = connection.autocommit
    connection.autocommit = True
    try:
        connection.execute("PRAGMA foreign_keys = ON").close()
    finally:
        connection.autocommit = previous_autocommit


def migrate_database(engine: Engine) -> None:
    config = Config()
    config.set_main_option("script_location", "beepcorn:migrations")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def get_data_dir() -> Path:
    return Path(os.environ.get("BEEPCORN_DATA_DIR", "data"))


def main() -> None:
    engine = create_database_engine(get_data_dir())
    try:
        migrate_database(engine)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
