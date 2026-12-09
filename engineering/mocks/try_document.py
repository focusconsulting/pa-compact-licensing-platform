"""Print the OpenAPI document of FSMB or NCCPA, cut down to the one call its local mock answers.

`just fsmb-try` and `just nccpa-try` give the result to Swagger UI, a web page that shows an
API and sends requests to it from its "Try it out" button. The printed document names the mock
as the server, so those requests go to the mock with the local credentials, not to the real
service.

Usage: python3 try_document.py <fsmb|nccpa> <the mock's URL>
"""

import json
import re
import sys
from pathlib import Path

# The API's tests hold the copy of each service's OpenAPI document.
_OPENAPI_DOCUMENTS_DIRECTORY = Path(__file__).parents[1] / 'api' / 'tests'

# For each mocked service: its OpenAPI document, the one call to keep, where the mock issues
# tokens, and the values Swagger UI fills in for the call.
_MOCKED_SERVICES = {
    'fsmb': {
        'document': 'fsmb_openapi.json',
        'path': '/v1/rosters/{customerKey}/members/{fid}/reports/current/data',
        'token_path': '/connect/token',
        'scopes': {'pdc.member_read': 'Read member information including reports.'},
        'examples': {'customerKey': 'me', 'fid': '999999915'},
    },
    'nccpa': {
        'document': 'nccpa_openapi.json',
        'path': '/CertificationStatus',
        'token_path': '/oauth/token',
        'scopes': {},
        'body_example': {'id': '1234560'},
    },
}


def build_openapi_document_for_mock(service_name: str, mock_url: str) -> dict:
    """Return the OpenAPI document of one service, changed so that Swagger UI calls its mock.

    ``service_name`` is ``fsmb`` or ``nccpa``, and ``mock_url`` is where the mock listens, such
    as ``http://localhost:8083``. The returned document keeps only the call the mock answers,
    names the mock as its server and as the place to get a token, and fills in example values
    the mock recognises.
    """
    service = _MOCKED_SERVICES[service_name]
    document = json.loads((_OPENAPI_DOCUMENTS_DIRECTORY / service['document']).read_text())
    operations = document['paths'][service['path']]
    document['paths'] = {service['path']: operations}
    document['servers'] = [{'url': mock_url, 'description': f'{service_name}-mock'}]
    document['components']['securitySchemes'] = {
        'oauth2': {
            'type': 'oauth2',
            'flows': {
                'clientCredentials': {
                    'tokenUrl': mock_url + service['token_path'],
                    'scopes': service['scopes'],
                }
            },
        }
    }
    document['security'] = [{'oauth2': list(service['scopes'])}]
    for operation in operations.values():
        operation['security'] = document['security']
        _fill_in_example_values(operation, service)
    document.pop('tags', None)
    document['components']['schemas'] = _schemas_used_by(
        operations, document['components']['schemas']
    )
    return document


def _fill_in_example_values(operation: dict, service: dict) -> None:
    """Set the example for each parameter and for the request body of ``operation``, in place."""
    for parameter in operation.get('parameters', []):
        parameter['example'] = service['examples'][parameter['name']]
    if 'body_example' in service:
        json_body = operation['requestBody']['content']['application/json']
        json_body['example'] = service['body_example']
        # The mock accepts only JSON, so the other request formats the document offers go.
        operation['requestBody']['content'] = {'application/json': json_body}


def _schemas_used_by(operations: dict, all_schemas: dict) -> dict:
    """Return the schemas that ``operations`` refers to, directly or through another schema.

    ``all_schemas`` holds every schema in the document, by name. Swagger UI lists every schema
    a document holds, so the rest are left out: the page then shows nothing the mock cannot
    answer.
    """
    used_names: set[str] = set()
    json_left_to_search = [json.dumps(operations)]
    while json_left_to_search:
        referenced = re.findall(r'#/components/schemas/(\w+)', json_left_to_search.pop())
        for schema_name in referenced:
            if schema_name not in used_names:
                used_names.add(schema_name)
                json_left_to_search.append(json.dumps(all_schemas[schema_name]))
    return {schema_name: all_schemas[schema_name] for schema_name in sorted(used_names)}


if __name__ == '__main__':
    print(json.dumps(build_openapi_document_for_mock(sys.argv[1], sys.argv[2])))
