"""The middleware that answers an unhandled exception with a 500 and logs it."""

import logging

import httpx
from starlette.types import Receive, Scope, Send

from licensing_api.request_logger import UnhandledExceptionMiddleware


async def _app_that_raises(scope: Scope, receive: Receive, send: Send) -> None:
    """Stand in for the app: raise on every request."""
    raise RuntimeError('boom')


async def _get_any_path_from_the_app_that_raises() -> httpx.Response:
    """Send one request through the middleware to ``_app_that_raises``, and return the response."""
    transport = httpx.ASGITransport(app=UnhandledExceptionMiddleware(_app_that_raises))
    async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
        return await client.get('/anything')


async def test_an_unhandled_exception_returns_500_internal_error():
    response = await _get_any_path_from_the_app_that_raises()

    assert (response.status_code, response.json()) == (
        500,
        {'code': 'INTERNAL_ERROR', 'details': ['Internal server error']},
    )


async def test_an_unhandled_exception_is_logged_with_the_exception(caplog):
    with caplog.at_level(logging.ERROR, logger='licensing_api.request_logger'):
        await _get_any_path_from_the_app_that_raises()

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
