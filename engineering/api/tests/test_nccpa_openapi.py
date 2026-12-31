"""The NCCPA model and request against NCCPA's OpenAPI document, a copy of which is nccpa_openapi.json.

`just nccpa-openapi` refreshes the document; a failure here then says what NCCPA changed. Where the
model differs from the document, DEVIATIONS records why.
"""

import json
import re
from pathlib import Path
from types import NoneType
from typing import Any, get_args

import pytest

from licensing_api import nccpa

_API_DOCUMENT = json.loads((Path(__file__).parent / 'nccpa_openapi.json').read_text())
_DOCUMENT_SCHEMAS: dict[str, Any] = _API_DOCUMENT['components']['schemas']
_CERTIFICATION_STATUS_OPERATION = _API_DOCUMENT['paths'][nccpa.CERTIFICATION_STATUS_PATH]['post']
_RESPONSE_SCHEMA = _DOCUMENT_SCHEMAS['CertificationStatusResponse']
_RESPONSE_MODEL = nccpa.NccpaCertificationStatusResponse

# property -> why the model differs from the document there. The reason is either the evidence
# that real NCCPA responses differ, such as "sandbox, PA ID n, 2027-01-10: lastName was absent",
# or why the client refuses what the document allows. Each entry frees only that property.
DEVIATIONS: dict[str, str] = {
    'certificationStatus': (
        'The document lets an answer leave the status out or send null. The model requires one, '
        'because an answer without a status says nothing about the PA and the Worker would '
        'store it as a certification that was found.'
    ),
}

# The model's fields, by the name NCCPA sends each under, less any that DEVIATIONS frees.
_CHECKED_MODEL_FIELDS_BY_ALIAS = {
    f.alias: f for f in _RESPONSE_MODEL.model_fields.values() if f.alias not in DEVIATIONS
}


def _get_documented_type_and_format(prop: dict[str, Any]) -> tuple[object, ...]:
    """Reduce a property of NCCPA's document to its type and format, the form ``_get_model_type_and_format`` gives."""
    return (prop['type'], prop.get('format'))


def _get_model_type_and_format(prop: dict[str, Any]) -> tuple[object, ...]:
    """Reduce a property of the model's JSON schema to its type and format, ignoring whether it may be null.

    An integer limited to 32 bits is given the format ``int32``, the document's name for it.
    """
    prop = next(p for p in prop.get('anyOf', [prop]) if p.get('type') != 'null')
    if '$ref' in prop:
        return ('enum',)
    if (prop.get('minimum'), prop.get('maximum')) == (-(2**31), 2**31 - 1):
        return (prop['type'], 'int32')
    return (prop['type'], prop.get('format'))


def test_the_document_still_takes_only_a_string_id_as_json():
    """The client sends ``{'id': '<PA ID>'}`` as JSON. This fails when NCCPA's document changes what the request takes."""
    request = _DOCUMENT_SCHEMAS['PaSearchModel']

    assert request['properties'].keys() == {'id'} and request['required'] == ['id']
    assert request['additionalProperties'] is False
    assert request['properties']['id']['type'] == 'string'
    assert 'application/json' in _CERTIFICATION_STATUS_OPERATION['requestBody']['content']


def test_the_response_schema_and_its_model_both_forbid_undocumented_fields():
    content = _CERTIFICATION_STATUS_OPERATION['responses']['200']['content']['application/json'][
        'schema'
    ]

    # The tests below compare the model with this schema, so it must be the one a 200 answers with.
    assert content['$ref'].rsplit('/', 1)[-1] == 'CertificationStatusResponse'
    assert _RESPONSE_SCHEMA['additionalProperties'] is False
    assert _RESPONSE_MODEL.model_config.get('extra') == 'forbid'


def test_the_model_has_exactly_the_documented_fields():
    documented = set(_RESPONSE_SCHEMA['properties']) - DEVIATIONS.keys()

    assert set(_CHECKED_MODEL_FIELDS_BY_ALIAS) == documented


def test_the_model_requires_exactly_the_fields_the_document_requires():
    required = [a for a, f in _CHECKED_MODEL_FIELDS_BY_ALIAS.items() if f.is_required()]

    # The document requires none today.
    assert required == _RESPONSE_SCHEMA.get('required', [])


def test_the_model_requires_a_certification_status_where_the_document_does_not():
    """The one entry in DEVIATIONS. This fails when NCCPA's document starts to require a status, and the entry can then go."""
    documented = _RESPONSE_SCHEMA['properties']['certificationStatus']
    status_field = _RESPONSE_MODEL.model_fields['certification_status']

    assert 'certificationStatus' not in _RESPONSE_SCHEMA.get('required', [])
    assert documented['nullable'] is True
    assert status_field.is_required()
    assert status_field.annotation is nccpa.CertificationStatus


def test_the_model_takes_null_exactly_where_the_document_does():
    for alias, field in _CHECKED_MODEL_FIELDS_BY_ALIAS.items():
        takes_null = (
            NoneType in get_args(field.annotation) and nccpa._NOT_NULL not in field.metadata
        )
        assert takes_null == _RESPONSE_SCHEMA['properties'][alias].get('nullable', False), alias


def test_the_model_has_the_documented_types():
    properties = _RESPONSE_MODEL.model_json_schema(by_alias=True)['properties']

    for alias in _CHECKED_MODEL_FIELDS_BY_ALIAS:
        spec = _RESPONSE_SCHEMA['properties'][alias]
        expected = (
            ('enum',) if alias == 'certificationStatus' else _get_documented_type_and_format(spec)
        )
        assert _get_model_type_and_format(properties[alias]) == expected, alias


def test_certification_status_has_the_values_the_document_describes():
    # The schema types it as a plain string; the 200 description lists the values in quotes.
    described = re.findall(
        r'"([^"]+)"', _CERTIFICATION_STATUS_OPERATION['responses']['200']['description']
    )

    assert _RESPONSE_SCHEMA['properties']['certificationStatus']['type'] == 'string'
    assert [s.value for s in nccpa.CertificationStatus] == described


def test_the_documented_responses_are_the_ones_the_client_expects():
    # 401 and 404 are not documented: NCCPA's security page describes the 401, and 404 for an unknown
    # PA is an assumption to confirm with NCCPA (engineering/docs/nccpa.md).
    assert set(_CERTIFICATION_STATUS_OPERATION['responses']) == {'200', '429', '503'}


# Each file holds one response of the local NCCPA mock to a certification status request.
_MOCK_STATUS_RESPONSES_BY_FILE_NAME: dict[str, dict[str, Any]] = {
    path.stem: json.loads(path.read_text())['response']
    for path in sorted(
        (Path(__file__).parents[2] / 'mocks' / 'nccpa' / 'mappings').glob('status-*.json')
    )
}
# The mock's other responses are errors, whose bodies the client does not read.
_MOCK_200_RESPONSES_BY_FILE_NAME = {
    file_name: response
    for file_name, response in _MOCK_STATUS_RESPONSES_BY_FILE_NAME.items()
    if response['status'] == 200
}


def _get_body_the_mock_would_send(response: dict[str, Any]) -> dict[str, Any]:
    """Return the JSON body of a mock mapping's response, with a PA ID filled into a templated one."""
    if 'jsonBody' in response:
        return response['jsonBody']
    # A templated mapping echoes the requested PA ID into paId.
    return json.loads(re.sub(r'\{\{jsonPath request\.body [^}]+\}\}', '1234560', response['body']))


@pytest.mark.parametrize(
    'response',
    _MOCK_200_RESPONSES_BY_FILE_NAME.values(),
    ids=_MOCK_200_RESPONSES_BY_FILE_NAME.keys(),
)
def test_every_200_response_the_mock_serves_is_one_the_model_accepts(response):
    """The local NCCPA mock must not serve a response the client would reject; ``model_validate`` raises for one."""
    _RESPONSE_MODEL.model_validate(_get_body_the_mock_would_send(response))
