"""Response shapes, page_query(), and paginate(). Every /api route answers with Data, Paged, or no body."""

from typing import Annotated

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from starlette.routing import BaseRoute

from licensing_api.__main__ import app
from licensing_api.errors import AppError, ErrorCode, app_error_handler, validation_error_handler
from licensing_api.repo.pagination import paginate
from licensing_api.repo.state import State
from licensing_api.responses import Data, Page, Paged, PageQuery, SortKey, page_query

# An app with one route, which returns the PageQuery that page_query() built from the request.
_page_query_app = FastAPI()
_page_query_app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]  # Starlette types a handler as taking any Exception
_page_query_app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]  # as above


@_page_query_app.get('/items', name='Items', description='Echoes the page query')
async def echo_page_query(
    query: Annotated[PageQuery, page_query('name', 'created', default_sort='-created')],
) -> dict:
    return {
        'page': query.page,
        'page_size': query.page_size,
        'offset': query.offset,
        'sort': [[key.field, key.descending] for key in query.sort],
    }


@pytest.fixture(scope='module')
def page_query_client():
    with TestClient(_page_query_app) as client:
        yield client


def test_data_puts_its_content_under_a_data_key():
    assert Data[int](data=3).model_dump() == {'data': 3}


def test_paged_puts_its_items_under_data_beside_the_page_number_size_and_total():
    page = PageQuery(page=2, page_size=10, sort=()).build_page(total=31)
    assert Paged[str](data=['a'], page=page).model_dump() == {
        'data': ['a'],
        'page': {'number': 2, 'size': 10, 'total': 31},
    }


def test_page_query_defaults_to_page_1_of_25_in_the_default_sort(page_query_client):
    assert page_query_client.get('/items').json() == {
        'page': 1,
        'page_size': 25,
        'offset': 0,
        'sort': [['created', True]],
    }


def test_page_query_returns_the_requested_page_size_and_sort(page_query_client):
    # The sort has a space and a trailing comma, which are ignored. A leading ``-`` sorts descending.
    response = page_query_client.get(
        '/items', params={'page': 3, 'page_size': 10, 'sort': 'name, -created,'}
    )

    assert response.json() == {
        'page': 3,
        'page_size': 10,
        'offset': 20,
        'sort': [['name', False], ['created', True]],
    }


@pytest.mark.parametrize(
    ('params', 'details'),
    [
        ({'page': 0}, ['query.page: Input should be greater than or equal to 1']),
        ({'page_size': 0}, ['query.page_size: Input should be greater than or equal to 1']),
        ({'page_size': 101}, ['query.page_size: Input should be less than or equal to 100']),
    ],
    ids=['page_0', 'page_size_0', 'page_size_101'],
)
def test_page_query_rejects_out_of_range_values(page_query_client, params, details):
    response = page_query_client.get('/items', params=params)

    assert response.status_code == 422
    assert response.json() == {'code': ErrorCode.ValidationError, 'details': details}


def test_page_query_accepts_the_smallest_page_and_the_largest_page_size(page_query_client):
    response = page_query_client.get('/items', params={'page': 1, 'page_size': 100})

    assert response.status_code == 200
    assert response.json() == {
        'page': 1,
        'page_size': 100,
        'offset': 0,
        'sort': [['created', True]],
    }


def test_page_query_rejects_a_sort_field_the_route_does_not_allow(page_query_client):
    response = page_query_client.get('/items', params={'sort': 'name,-ssn'})

    assert response.status_code == 422
    assert response.json() == {
        'code': ErrorCode.ValidationError,
        'details': ['query.sort: cannot sort by ssn'],
    }


def test_page_query_raises_for_a_default_sort_the_route_does_not_allow():
    with pytest.raises(ValueError, match='not sortable'):
        page_query('name', default_sort='created')


_FIVE_STATE_CODES = ('KS', 'NE', 'OK', 'IA', 'MO')
_SORT_BY_NAME_ASCENDING = SortKey(field='name', descending=False)


async def _fetch_page_of_two_state_codes(
    db_session: AsyncSession, page_number: int, *sort: SortKey
) -> tuple[list[str], int]:
    """Return the codes on one page of the five states, two to a page, and the total ``paginate`` reports.

    The states can be sorted by ``name``, or by ``code_length``, which is 2 for every state.
    Rows that sort equally are ordered by code.
    """
    statement = select(State).where(col(State.code).in_(_FIVE_STATE_CODES))
    rows, total = await paginate(
        db_session,
        statement,
        PageQuery(page=page_number, page_size=2, sort=sort),
        {'name': col(State.name), 'code_length': func.length(col(State.code))},
        tiebreaker=col(State.code),
    )
    return [state.code for state in rows], total


async def test_paginate_returns_each_page_of_two_and_the_total_of_five(db_session):
    assert await _fetch_page_of_two_state_codes(db_session, 1, _SORT_BY_NAME_ASCENDING) == (
        ['IA', 'KS'],
        5,
    )
    assert await _fetch_page_of_two_state_codes(db_session, 2, _SORT_BY_NAME_ASCENDING) == (
        ['MO', 'NE'],
        5,
    )
    assert await _fetch_page_of_two_state_codes(db_session, 3, _SORT_BY_NAME_ASCENDING) == (
        ['OK'],
        5,
    )


async def test_paginate_returns_no_rows_and_the_total_for_a_page_past_the_last(db_session):
    assert await _fetch_page_of_two_state_codes(db_session, 4, _SORT_BY_NAME_ASCENDING) == ([], 5)


async def test_paginate_sorts_descending_when_the_sort_key_is_descending(db_session):
    by_name_descending = SortKey(field='name', descending=True)

    assert await _fetch_page_of_two_state_codes(db_session, 1, by_name_descending) == (
        ['OK', 'NE'],
        5,
    )


async def test_paginate_orders_rows_with_equal_sort_values_by_the_tiebreaker_column(db_session):
    # Every code is two characters long, so all five states tie, and come back in order of code.
    by_code_length = SortKey(field='code_length', descending=True)

    assert await _fetch_page_of_two_state_codes(db_session, 1, by_code_length) == (['IA', 'KS'], 5)
    assert await _fetch_page_of_two_state_codes(db_session, 2, by_code_length) == (['MO', 'NE'], 5)


async def test_paginate_with_no_sort_orders_by_the_tiebreaker_column(db_session):
    assert await _fetch_page_of_two_state_codes(db_session, 1) == (['IA', 'KS'], 5)


def test_build_page_returns_the_page_number_size_and_total():
    assert PageQuery(page=1, page_size=25, sort=()).build_page(0) == Page(
        number=1, size=25, total=0
    )


def _get_paths_with_unwrapped_bodies(routes: list[BaseRoute]) -> list[str]:
    """Return the path of each /api route outside /api/health whose response body is neither Data, Paged, nor empty."""
    return [
        route.path
        for route in iter_route_contexts(routes)
        if isinstance(route.original_route, APIRoute)
        and route.path is not None
        and route.path.startswith('/api')
        and not route.path.startswith('/api/health')
        and not (route.response_model is None or issubclass(route.response_model, (Data, Paged)))
    ]


def test_every_api_route_answers_with_data_paged_or_no_body():
    assert _get_paths_with_unwrapped_bodies(app.routes) == []


class _Thing(BaseModel):
    name: str


# An app with one route for each kind of response body: Data, Paged, empty, and a model on its own.
_response_shapes_app = FastAPI()


@_response_shapes_app.get('/api/data', name='Data', description='One thing')
async def return_a_thing_in_data() -> Data[_Thing]:
    return Data(data=_Thing(name='a'))


@_response_shapes_app.get('/api/paged', name='Paged', description='A page of things')
async def return_a_page_of_things() -> Paged[_Thing]:
    return Paged(data=[], page=Page(number=1, size=25, total=0))


@_response_shapes_app.delete('/api/empty', name='Empty', description='No body', status_code=204)
async def return_no_body() -> None:
    return None


@_response_shapes_app.get('/api/bare', name='Bare', description='A bare thing')
async def return_a_thing_on_its_own() -> _Thing:
    return _Thing(name='a')


def test_the_unwrapped_body_check_reports_only_the_route_that_returns_a_model_on_its_own():
    """Shows the check in the test above can fail: it passes Data, Paged, and empty bodies, and reports any other."""
    assert _get_paths_with_unwrapped_bodies(_response_shapes_app.routes) == ['/api/bare']
