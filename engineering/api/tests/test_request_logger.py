import logging

import httpx
from starlette.types import Receive, Scope, Send

from licensing_api.request_logger import UnhandledExceptionMiddleware


async def _app_that_raises(scope: Scope, receive: Receive, send: Send) -> None:
    raise RuntimeError('boom')


async def test_an_unhandled_exception_returns_500_and_is_logged(caplog):
    transport = httpx.ASGITransport(app=UnhandledExceptionMiddleware(_app_that_raises))

    with caplog.at_level(logging.ERROR, logger='licensing_api.request_logger'):
        async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.get('/anything')

    assert response.status_code == 500
    assert response.json() == {'code': 'INTERNAL_ERROR', 'details': ['Internal server error']}
    (record,) = [r for r in caplog.records if r.name == 'licensing_api.request_logger']
    assert record.message == 'Unhandled exception'
    assert isinstance(record.exc_info[1], RuntimeError)


async def test_a_non_http_scope_is_passed_to_the_app_unchanged():
    scopes_the_app_received = []

    async def _app_that_records_its_scope(scope: Scope, receive: Receive, send: Send) -> None:
        scopes_the_app_received.append(scope)

    await UnhandledExceptionMiddleware(_app_that_records_its_scope)(
        {'type': 'lifespan'},
        None,  # type: ignore[arg-type]  # the middleware hands receive and send on without calling them
        None,  # type: ignore[arg-type]  # as above
    )

    assert scopes_the_app_received == [{'type': 'lifespan'}]
