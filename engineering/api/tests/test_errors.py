import json
from unittest.mock import MagicMock

from fastapi import HTTPException

from licensing_api.errors import ErrorCode, http_exception_handler, validation_error_handler


def test_unknown_route_returns_404_as_an_error_response(client):
    response = client.get('/api/nonexistent')

    assert (response.status_code, response.json()) == (
        404,
        {'code': ErrorCode.HttpError, 'details': ['Not Found']},
    )


def test_a_request_with_no_authorization_header_returns_401_as_an_error_response(client):
    # FastAPI raises this 401 itself, before any of the API's code runs. The response still
    # has the API's error format.
    response = client.get('/api/me')

    assert (response.status_code, response.json()) == (
        401,
        {'code': ErrorCode.HttpError, 'details': ['Not authenticated']},
    )


async def test_http_exception_string_detail_propagates_to_response_body():
    http_exception = HTTPException(status_code=404, detail='Not Found')

    response = await http_exception_handler(MagicMock(), http_exception)

    assert response.status_code == 404
    assert json.loads(bytes(response.body)) == {
        'code': ErrorCode.HttpError,
        'details': ['Not Found'],
    }


async def test_http_exception_non_string_detail_is_written_as_a_string_in_response_body():
    http_exception = HTTPException(status_code=400, detail={'field': 'error'})

    response = await http_exception_handler(MagicMock(), http_exception)

    assert response.status_code == 400
    assert json.loads(bytes(response.body)) == {
        'code': ErrorCode.HttpError,
        'details': ["{'field': 'error'}"],
    }


async def test_http_exception_headers_propagate_to_response():
    http_exception = HTTPException(
        status_code=401, detail='Unauthorized', headers={'WWW-Authenticate': 'Bearer'}
    )

    response = await http_exception_handler(MagicMock(), http_exception)

    assert response.status_code == 401
    assert response.headers.get('www-authenticate') == 'Bearer'


async def test_validation_error_becomes_a_422_with_its_location_and_message():
    validation_error = MagicMock()
    validation_error.errors.return_value = [{'loc': ('body', 'name'), 'msg': 'field required'}]

    response = await validation_error_handler(MagicMock(), validation_error)

    assert response.status_code == 422
    assert json.loads(bytes(response.body)) == {
        'code': ErrorCode.ValidationError,
        'details': ['body.name: field required'],
    }


async def test_several_validation_errors_become_one_detail_each_in_order():
    validation_error = MagicMock()
    validation_error.errors.return_value = [
        {'loc': ('body', 'email'), 'msg': 'invalid email'},
        {'loc': ('body', 'age'), 'msg': 'must be positive'},
    ]

    response = await validation_error_handler(MagicMock(), validation_error)

    assert response.status_code == 422
    assert json.loads(bytes(response.body)) == {
        'code': ErrorCode.ValidationError,
        'details': ['body.email: invalid email', 'body.age: must be positive'],
    }
