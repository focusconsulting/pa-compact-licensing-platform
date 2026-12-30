"""The report models against FSMB's OpenAPI document, a copy of which is fsmb_openapi.json.

`just fsmb-openapi` refreshes the document; a failure here then says what FSMB changed. Where real
reports differ from the document, the model follows the reports and DEVIATIONS records why.
"""

import json
from pathlib import Path
from types import NoneType
from typing import Any, get_args

import pytest
from pydantic import BaseModel

from licensing_api import fsmb

_REPORT_API_DOCUMENT = json.loads((Path(__file__).parent / 'fsmb_openapi.json').read_text())
_REPORT_DOCUMENT_SCHEMAS: dict[str, Any] = _REPORT_API_DOCUMENT['components']['schemas']
_REPORT_PATH = '/v1/rosters/{customerKey}/members/{fid}/reports/current/data'


def _collect_schemas_reachable_from(name: str, found: list[str]) -> list[str]:
    """Add to ``found`` the schema ``name`` and every schema its properties refer to, directly or through another schema, and return ``found``."""
    if name not in found:
        found.append(name)
        for prop in _REPORT_DOCUMENT_SCHEMAS[name].get('properties', {}).values():
            for ref in _get_referenced_schema_names(prop):
                _collect_schemas_reachable_from(ref, found)
    return found


def _get_referenced_schema_names(prop: dict[str, Any]) -> list[str]:
    if '$ref' in prop:
        return [prop['$ref'].rsplit('/', 1)[-1]]
    nested = [*prop.get('oneOf', []), *([prop['items']] if 'items' in prop else [])]
    return [ref for p in nested for ref in _get_referenced_schema_names(p)]


_REPORT_OBJECT_SCHEMA_NAMES = [
    n
    for n in _collect_schemas_reachable_from('Report', [])
    if 'properties' in _REPORT_DOCUMENT_SCHEMAS[n]
]

# (schema, property) -> the evidence that real FSMB reports differ from the document there, such
# as "demo report for FID n, 2026-12-01: issuerName is the state's name". Each entry frees only
# that property from the checks below. engineering/docs/fsmb.md says when and how to add one.
DEVIATIONS: dict[tuple[str, str], str] = {}


def _get_deviating_properties(schema: str) -> set[str]:
    return {prop for name, prop in DEVIATIONS if name == schema}


def _get_model_for_schema(schema: str) -> type[BaseModel]:
    return getattr(fsmb, f'Fsmb{schema}')


def _get_documented_type_and_constraints(prop: dict[str, Any]) -> tuple[object, ...]:
    """Reduce a property of FSMB's document to its type and constraints, ignoring whether it may be null.

    The result has the form ``_get_model_type_and_constraints`` gives, so the two are equal when the model follows the document.
    """
    if 'oneOf' in prop:
        return _get_documented_type_and_constraints(
            next(p for p in prop['oneOf'] if p.get('type') != 'null')
        )
    if '$ref' in prop:
        return ('ref', prop['$ref'].rsplit('/', 1)[-1])
    types = set(prop['type'] if isinstance(prop['type'], list) else [prop['type']]) - {'null'}
    if 'integer' in types:
        return ('integer',)
    if types == {'array'}:
        return ('array', _get_documented_type_and_constraints(prop['items']), prop.get('maxItems'))
    if types == {'string'}:
        lengths = (prop.get('minLength'), prop.get('maxLength'), prop.get('pattern'))
        return ('string', prop.get('format'), *lengths)
    return (types.pop(),)


def _get_model_type_and_constraints(prop: dict[str, Any]) -> tuple[object, ...]:
    """Reduce a property of a model's JSON schema to its type and constraints, ignoring whether it may be null."""
    if 'anyOf' in prop:
        return _get_model_type_and_constraints(
            next(p for p in prop['anyOf'] if p.get('type') != 'null')
        )
    if '$ref' in prop:
        return ('ref', prop['$ref'].rsplit('/', 1)[-1].removeprefix('Fsmb'))
    if prop['type'] == 'array':
        return ('array', _get_model_type_and_constraints(prop['items']), prop.get('maxItems'))
    if prop['type'] == 'string':
        lengths = (prop.get('minLength'), prop.get('maxLength'), prop.get('pattern'))
        return ('string', prop.get('format'), *lengths)
    return (prop['type'],)


def _is_nullable_in_document(prop: dict[str, Any]) -> bool:
    types = prop.get('type', [])
    return 'null' in types or any(p.get('type') == 'null' for p in prop.get('oneOf', []))


def test_every_deviation_names_a_report_schema_and_its_evidence():
    assert all(
        name in _REPORT_OBJECT_SCHEMA_NAMES and evidence.strip()
        for (name, _), evidence in DEVIATIONS.items()
    )


def test_every_report_schema_has_a_model():
    missing = [name for name in _REPORT_OBJECT_SCHEMA_NAMES if not hasattr(fsmb, f'Fsmb{name}')]

    # FSMB's document has 23 today. The count shows the walk from Report found them: with none,
    # this test and the three parametrised over the schemas would pass without checking anything.
    assert len(_REPORT_OBJECT_SCHEMA_NAMES) == 23
    assert missing == []


@pytest.mark.parametrize('schema', _REPORT_OBJECT_SCHEMA_NAMES)
def test_a_model_has_exactly_the_documented_fields(schema):
    model = _get_model_for_schema(schema)
    documented = set(_REPORT_DOCUMENT_SCHEMAS[schema]['properties'])
    deviating = _get_deviating_properties(schema)

    assert {f.alias for f in model.model_fields.values()} - deviating == documented - deviating


@pytest.mark.parametrize('schema', _REPORT_OBJECT_SCHEMA_NAMES)
def test_a_model_requires_exactly_the_fields_the_document_requires(schema):
    model = _get_model_for_schema(schema)
    documented = set(_REPORT_DOCUMENT_SCHEMAS[schema].get('required', []))
    deviating = _get_deviating_properties(schema)

    required = {f.alias for f in model.model_fields.values() if f.is_required()}
    assert required - deviating == documented - deviating


@pytest.mark.parametrize('schema', _REPORT_OBJECT_SCHEMA_NAMES)
def test_a_model_takes_null_exactly_where_the_document_does(schema):
    model = _get_model_for_schema(schema)
    spec = _REPORT_DOCUMENT_SCHEMAS[schema]['properties']

    for field in model.model_fields.values():
        if field.alias in _get_deviating_properties(schema):
            continue
        takes_null = NoneType in get_args(field.annotation) and fsmb._NOT_NULL not in field.metadata
        assert takes_null == _is_nullable_in_document(spec[field.alias]), field.alias


@pytest.mark.parametrize('schema', _REPORT_OBJECT_SCHEMA_NAMES)
def test_a_model_has_the_documented_types_and_constraints(schema):
    model = _get_model_for_schema(schema)
    spec = _REPORT_DOCUMENT_SCHEMAS[schema]['properties']
    properties = model.model_json_schema(by_alias=True)['properties']

    for alias, prop in spec.items():
        if alias in _get_deviating_properties(schema):
            continue
        assert _get_model_type_and_constraints(
            properties[alias]
        ) == _get_documented_type_and_constraints(prop), alias


def test_board_action_status_has_the_documented_values():
    assert [s.value for s in fsmb.BoardActionStatus] == _REPORT_DOCUMENT_SCHEMAS[
        'BoardActionStatus'
    ]['enum']


def test_the_document_lists_only_the_responses_the_client_handles():
    """``get_current_report`` has a branch for each of these statuses. A status FSMB adds to its document fails this test, so that someone decides what the client does with it."""
    documented = set(_REPORT_API_DOCUMENT['paths'][_REPORT_PATH]['get']['responses'])

    assert documented == {'200', '204', '400', '401', '404'}


def _read_mock_200_response_bodies_by_file_name(file_name_pattern: str) -> dict[str, Any]:
    """Return the JSON body of each 200 response the local FSMB mock serves from a file matching ``file_name_pattern``.

    The mock's other responses are errors, whose bodies the client does not read.
    """
    mapping_files = sorted(
        (Path(__file__).parents[2] / 'mocks' / 'fsmb' / 'mappings').glob(file_name_pattern)
    )
    responses = {path.stem: json.loads(path.read_text())['response'] for path in mapping_files}
    return {
        file_name: response['jsonBody']
        for file_name, response in responses.items()
        if response['status'] == 200
    }


_MOCK_REPORTS_BY_FILE_NAME = _read_mock_200_response_bodies_by_file_name('report-*.json')


@pytest.mark.parametrize(
    'report', _MOCK_REPORTS_BY_FILE_NAME.values(), ids=_MOCK_REPORTS_BY_FILE_NAME.keys()
)
def test_every_report_the_mock_serves_is_one_the_model_accepts(report):
    """The local FSMB mock must not serve a report the client would reject; ``model_validate`` raises for one."""
    fsmb.FsmbReport.model_validate(report)


# Search: FSMB's v2 document, a copy of which is fsmb_openapi_search.json.

_SEARCH_API_DOCUMENT = json.loads((Path(__file__).parent / 'fsmb_openapi_search.json').read_text())
_SEARCH_DOCUMENT_SCHEMAS: dict[str, Any] = _SEARCH_API_DOCUMENT['components']['schemas']
_SEARCH_PATH = '/v2/rosters/{customerKey}/search'
# The v2 document declares Date as an empty schema; v1's says what it is.
_DATE_SCHEMA = {'type': 'string', 'format': 'date'}


def _get_search_property_schema(prop: dict[str, Any]) -> dict[str, Any]:
    """Return the variant of a search property that is not null, with the v2 document's empty Date schema replaced by v1's."""
    variants = [p for p in prop.get('oneOf', [prop]) if p.get('type') != 'null']
    (variant,) = variants
    return _DATE_SCHEMA if variant.get('$ref', '').endswith('/Date') else variant


def test_the_search_request_has_exactly_the_documented_fields():
    model = fsmb.FsmbPhysicianSearchRequest
    documented = set(_SEARCH_DOCUMENT_SCHEMAS['PhysicianSearchRequest']['properties'])

    assert {f.alias for f in model.model_fields.values()} == documented


def test_the_search_request_requires_exactly_the_fields_the_document_requires():
    model = fsmb.FsmbPhysicianSearchRequest
    documented = set(_SEARCH_DOCUMENT_SCHEMAS['PhysicianSearchRequest']['required'])

    assert {f.alias for f in model.model_fields.values() if f.is_required()} == documented


def test_the_search_request_takes_null_exactly_where_the_document_does():
    model = fsmb.FsmbPhysicianSearchRequest
    spec = _SEARCH_DOCUMENT_SCHEMAS['PhysicianSearchRequest']['properties']

    for field in model.model_fields.values():
        takes_null = NoneType in get_args(field.annotation)
        assert takes_null == _is_nullable_in_document(spec[field.alias]), field.alias


def test_the_search_request_has_the_documented_types_and_constraints():
    model = fsmb.FsmbPhysicianSearchRequest
    spec = _SEARCH_DOCUMENT_SCHEMAS['PhysicianSearchRequest']['properties']
    properties = model.model_json_schema(by_alias=True)['properties']

    for alias, prop in spec.items():
        assert _get_model_type_and_constraints(
            properties[alias]
        ) == _get_documented_type_and_constraints(_get_search_property_schema(prop)), alias


def test_the_api_document_still_says_a_search_answers_one_result_not_the_paged_list_fsmb_sends():
    # FSMB's written documentation and examples answer a paged list, which the models follow;
    # the OpenAPI document says one {fid, name}. When this fails FSMB has changed one of them:
    # check which, and hold FsmbPhysicianSearchResults to the document if it now agrees.
    responses = _SEARCH_API_DOCUMENT['paths'][_SEARCH_PATH]['post']['responses']
    schema = responses['200']['content']['application/json']['schema']

    assert schema == {'$ref': '#/components/schemas/SearchResult'}


def test_the_search_document_lists_only_the_responses_the_client_handles():
    """``search_physicians`` returns the results of a 200, retries a 401, and raises for anything else. A status FSMB adds to its document fails this test, so that someone decides what the client does with it."""
    responses = _SEARCH_API_DOCUMENT['paths'][_SEARCH_PATH]['post']['responses']

    assert set(responses) == {'200', '400', '401'}


_MOCK_SEARCH_RESULTS_BY_FILE_NAME = _read_mock_200_response_bodies_by_file_name('search-*.json')


@pytest.mark.parametrize(
    'search_results',
    _MOCK_SEARCH_RESULTS_BY_FILE_NAME.values(),
    ids=_MOCK_SEARCH_RESULTS_BY_FILE_NAME.keys(),
)
def test_every_search_result_the_mock_answers_with_is_one_the_model_accepts(search_results):
    """The local FSMB mock must not answer a search with a body the client would reject; ``model_validate`` raises for one."""
    fsmb.FsmbPhysicianSearchResults.model_validate(search_results)
