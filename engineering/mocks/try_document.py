"""Print an API's OpenAPI document cut down to the call its mock answers, aimed at that mock.

`just fsmb-try` and `just nccpa-try` hand the result to Swagger UI, so "Try it out" calls the
local mock with the local credentials instead of the real service.
"""

import json
import re
import sys
from pathlib import Path

_TESTS = Path(__file__).parents[1] / 'api' / 'tests'

_APIS = {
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


def try_document(name: str, mock_url: str) -> dict:
    """The document for `name`, with its one call, the mock as its server, and the mock's token URL."""
    api = _APIS[name]
    document = json.loads((_TESTS / api['document']).read_text())
    operations = document['paths'][api['path']]
    document['paths'] = {api['path']: operations}
    document['servers'] = [{'url': mock_url, 'description': f'{name}-mock'}]
    document['components']['securitySchemes'] = {
        'oauth2': {
            'type': 'oauth2',
            'flows': {
                'clientCredentials': {
                    'tokenUrl': mock_url + api['token_path'],
                    'scopes': api['scopes'],
                }
            },
        }
    }
    document['security'] = [{'oauth2': list(api['scopes'])}]
    for operation in operations.values():
        operation['security'] = document['security']
        for parameter in operation.get('parameters', []):
            parameter['example'] = api['examples'][parameter['name']]
        if 'body_example' in api:
            json_body = operation['requestBody']['content']['application/json']
            json_body['example'] = api['body_example']
            # The mock, like the client, speaks only application/json.
            operation['requestBody']['content'] = {'application/json': json_body}
    document.pop('tags', None)
    # Keep only the schemas the call reaches, so the page lists nothing the mock can't answer.
    schemas = document['components']['schemas']
    reached: set[str] = set()
    pending = [json.dumps(operations)]
    while pending:
        for schema in re.findall(r'#/components/schemas/(\w+)', pending.pop()):
            if schema not in reached:
                reached.add(schema)
                pending.append(json.dumps(schemas[schema]))
    document['components']['schemas'] = {name: schemas[name] for name in sorted(reached)}
    return document


if __name__ == '__main__':
    print(json.dumps(try_document(sys.argv[1], sys.argv[2])))
