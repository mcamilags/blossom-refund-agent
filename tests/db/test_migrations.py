from db.models import Base
from db.session import make_engine
from sqlalchemy import URL, Engine, inspect

from tests.conftest import downgrade, migrate, recreate


def test_migrations_create_every_table(app_db: Engine) -> None:
    inspector = inspect(app_db)
    found = {
        f"{schema}.{table}"
        for schema in ("core", "app")
        for table in inspector.get_table_names(schema=schema)
    }
    expected = {f"{table.schema}.{table.name}" for table in Base.metadata.sorted_tables}
    assert found == expected


def test_migrations_can_be_undone_and_redone(database_url: URL) -> None:
    # Its own database, so undoing the schema doesn't wipe the other tests' data.
    url = database_url.set(database=f"{database_url.database}_migrations")
    recreate(url)
    engine = make_engine(url.render_as_string(hide_password=False))
    try:
        migrate(url)
        downgrade(url)
        assert inspect(engine).get_table_names(schema="core") == []
        migrate(url)
        assert "transactions" in inspect(engine).get_table_names(schema="core")
    finally:
        engine.dispose()
