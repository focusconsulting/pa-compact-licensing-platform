import yoyo

from licensing_api.config import settings
from licensing_api.migrations import _MIGRATIONS_DIR


def test_no_migration_is_pending_after_startup(client) -> None:
    # The client fixture starts the app, and startup applies the migrations.
    backend = yoyo.get_backend(settings.sync_db_url)
    pending = backend.to_apply(yoyo.read_migrations(str(_MIGRATIONS_DIR)))

    assert [m.id for m in pending] == []
