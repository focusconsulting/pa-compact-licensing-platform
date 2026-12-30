"""The committed OpenAPI document matches the code, and every body a route returns has an example to mock."""

import json
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from licensing_api.__main__ import app
from licensing_api.responses import example
from scripts.export_openapi import STATUS_ENUMS, build_openapi_document

_COMMITTED_OPENAPI_PATH = Path(__file__).parents[1] / 'openapi.json'
_COMPONENT_SCHEMAS = build_openapi_document()['components']['schemas']
# The names of the Data and Paged schemas, which wrap another model, start with these. They
# carry no example: Prism, the mock API server the client is developed against, builds theirs
# from the examples of the models they wrap.
_WRAPPER_SCHEMA_PREFIXES = ('Data_', 'Paged_')


def test_the_committed_openapi_document_equals_the_one_built_from_the_code():
    # The client generates its types and mock server from the committed file, so a change to
    # a route that is not exported would leave the client working against an old API.
    assert json.loads(_COMMITTED_OPENAPI_PATH.read_text()) == build_openapi_document(), (
        'run `just openapi`'
    )


@pytest.mark.parametrize('enum', STATUS_ENUMS, ids=lambda enum: enum.__name__)
def test_each_status_enum_the_client_labels_is_in_the_document_with_all_its_values(enum):
    assert _COMPONENT_SCHEMAS[enum.__name__] == TypeAdapter(enum).json_schema()


def _get_model_names_in_body(schema: dict) -> set[str]:
    """Return the names of the models a response body holds: the schema it names, or for a Data or Paged body, the schemas its properties name."""
    schema_reference = schema.get('$ref') or schema.get('items', {}).get('$ref')
    if schema_reference is None:
        return set()
    name = schema_reference.rsplit('/', 1)[1]
    if not name.startswith(_WRAPPER_SCHEMA_PREFIXES):
        return {name}
    return set().union(
        *(
            _get_model_names_in_body(property_schema)
            for property_schema in _COMPONENT_SCHEMAS[name]['properties'].values()
        )
    )


def _get_model_names_in_success_bodies() -> set[str]:
    """Return the names of the models held by the body of any route's 2xx response."""
    model_names = set()
    for operations in app.openapi()['paths'].values():
        for operation in operations.values():
            for status, response in operation['responses'].items():
                if status.startswith('2') and 'content' in response:
                    model_names |= _get_model_names_in_body(
                        response['content']['application/json']['schema']
                    )
    return model_names


def test_every_success_body_has_an_example():
    model_names = _get_model_names_in_success_bodies()

    # Two known models, one from a Data body and one from a Paged body, show the search finds both kinds.
    assert {'CurrentUser', 'Page'} <= model_names
    without_an_example = sorted(
        name for name in model_names if 'examples' not in _COMPONENT_SCHEMAS[name]
    )
    assert without_an_example == []


def test_an_example_that_omits_a_required_field_of_its_model_raises_a_validation_error():
    class ModelWhoseExampleLeavesOutItsOnlyField(BaseModel):
        model_config = ConfigDict(json_schema_extra=example(email='pat.morgan@example.com'))

        email_address: str

    with pytest.raises(ValidationError):
        ModelWhoseExampleLeavesOutItsOnlyField.model_json_schema()


def _is_nullable(property_schema: dict) -> bool:
    """Return whether the schema of a model's field lets the field be null."""
    return any(option.get('type') == 'null' for option in property_schema.get('anyOf', []))


def test_an_example_is_null_only_where_its_field_is_nullable():
    """A required field an example leaves out comes back as null, which suits only a nullable field."""
    null_in_a_field_that_is_not_nullable = sorted(
        f'{name}.{field}'
        for name, schema in _COMPONENT_SCHEMAS.items()
        for example in schema.get('examples', [])
        for field, value in example.items()
        if value is None and not _is_nullable(schema['properties'][field])
    )
    assert null_in_a_field_that_is_not_nullable == []


def test_every_route_documents_its_422_response_as_the_error_response():
    for operations in app.openapi()['paths'].values():
        for operation in operations.values():
            schema = operation['responses']['422']['content']['application/json']['schema']
            assert schema == {'$ref': '#/components/schemas/ErrorResponse'}
