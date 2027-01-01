"""The flow documents in product/context/flows/ and the code say the same thing.

The flows are what product and engineering agree a status or event means, so these tests fail
when the code changes without its flow. They read documents that are not delivered to the
client's repository, so this directory is not delivered either (scripts/deliver/exclude.txt).
"""

import re
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path

from licensing_api.repo.domain_event import EventType
from licensing_api.repo.participation_application import (
    APPLICATION_TRANSITIONS,
    ApplicationStatus,
)
from licensing_api.repo.privilege_request import (
    PRIVILEGE_REQUEST_TRANSITIONS,
    PrivilegeRequestStatus,
)

_FLOWS_DIRECTORY = Path(__file__).parents[4] / 'product/context/flows'
_STATE_MACHINES_FLOW_PATH = _FLOWS_DIRECTORY / '06-state-machines.md'
_EVENT_CATALOGUE_FLOW_PATH = _FLOWS_DIRECTORY / '07-domain-event-catalogue.md'


def _read_diagram_transitions(heading: str) -> set[tuple[str, str]]:
    """Return each (from status, to status) arrow in the diagram under ``heading`` in the state machines flow, leaving out the arrows to and from its start and end markers."""
    section = _STATE_MACHINES_FLOW_PATH.read_text().split(f'## {heading}')[1].split('\n## ')[0]
    diagram = section.split('```mermaid')[1].split('```')[0]
    return {
        (source, target)
        for source, target in re.findall(r'^\s*(\S+) --> (\S+?):?(?:\s|$)', diagram, re.MULTILINE)
        if '[*]' not in (source, target)
    }


def _list_transitions_in_the_code[S: StrEnum](
    transitions: Mapping[S, frozenset[S]],
) -> set[tuple[str, str]]:
    """Return each (from status, to status) pair that ``transitions``, a transition table in the code, allows."""
    return {
        (source.value, target.value)
        for source, targets in transitions.items()
        for target in targets
    }


def test_the_state_machines_flow_has_exactly_the_application_transitions_in_the_code():
    assert _read_diagram_transitions('Participation application') == _list_transitions_in_the_code(
        APPLICATION_TRANSITIONS
    )


def test_every_application_status_is_in_the_state_machines_flow():
    statuses_in_the_diagram = {
        status
        for transition in _read_diagram_transitions('Participation application')
        for status in transition
    }

    assert statuses_in_the_diagram == {status.value for status in ApplicationStatus}


def test_the_state_machines_flow_has_exactly_the_privilege_request_transitions_in_the_code():
    assert _read_diagram_transitions('Privilege request') == _list_transitions_in_the_code(
        PRIVILEGE_REQUEST_TRANSITIONS
    )


def test_every_privilege_request_status_is_in_the_state_machines_flow():
    statuses_in_the_diagram = {
        status
        for transition in _read_diagram_transitions('Privilege request')
        for status in transition
    }

    assert statuses_in_the_diagram == {status.value for status in PrivilegeRequestStatus}


def _read_event_names_in_the_catalogue_flow() -> set[str]:
    """Return the event names in the table under "Events the pilot builds" in the event catalogue flow.

    The table writes ``a.b`` / ``.c`` as shorthand for ``a.b`` and ``a.c``.
    """
    section = (
        _EVENT_CATALOGUE_FLOW_PATH.read_text()
        .split('## Events the pilot builds')[1]
        .split('\n## ')[0]
    )
    names: set[str] = set()
    for row in section.splitlines():
        if not row.startswith('| `'):
            continue
        entity = ''
        for token in re.findall(r'`([a-z_.]+)`', row.split('|')[1]):
            if token.startswith('.'):
                names.add(entity + token)
            else:
                entity = token.split('.')[0]
                names.add(token)
    return names


def test_the_event_types_in_the_code_equal_those_in_the_event_catalogue_flow():
    assert {event.value for event in EventType} == _read_event_names_in_the_catalogue_flow()
