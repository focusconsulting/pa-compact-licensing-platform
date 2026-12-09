"""The computed-status functions in the database are the queries in licensing_api/repo/status.py (ADR-0005)."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from licensing_api.migrations import run_migrations
from licensing_api.repo.status import STATUS_FUNCTIONS, get_function_body_sql, status_ddl
from tests.conftest import TEST_SETTINGS

_SELECT_FUNCTION_BODY = text('SELECT prosrc FROM pg_proc WHERE proname = :name')


async def test_each_status_function_in_the_database_has_the_body_defined_in_code(db_session):
    for function in STATUS_FUNCTIONS:
        body_in_database = await db_session.scalar(_SELECT_FUNCTION_BODY, {'name': function.name})
        assert body_in_database == get_function_body_sql(function)


async def test_running_migrations_with_none_pending_replaces_a_stale_status_function(client):
    """The functions are rewritten at every start-up, so a change to a query needs no migration."""
    stale_definition = status_ddl()[0].replace('$body$\n', '$body$\n-- an older definition\n', 1)
    engine = create_async_engine(TEST_SETTINGS.db_url, poolclass=NullPool)
    async with engine.begin() as connection:
        await connection.execute(text(stale_definition))
    try:
        run_migrations()

        async with engine.connect() as connection:
            body_in_database = await connection.scalar(
                _SELECT_FUNCTION_BODY, {'name': STATUS_FUNCTIONS[0].name}
            )
        assert body_in_database == get_function_body_sql(STATUS_FUNCTIONS[0])
    finally:
        await engine.dispose()


def test_status_ddl_lists_every_function_before_any_view():
    """Each view calls one of the functions, and the database refuses to create a view that calls a function it does not have yet."""
    creates_a_function = [
        statement.startswith('CREATE OR REPLACE FUNCTION') for statement in status_ddl()
    ]

    functions_then_views = [True] * len(STATUS_FUNCTIONS) + [False] * len(STATUS_FUNCTIONS)
    assert creates_a_function == functions_then_views
