"""The flow documents in product/context/flows/ and the code say the same thing.

The flows are what product and engineering agree a status or event means, so these tests fail
when the code changes without its flow. They read documents that are not delivered to the
client's repository, so this directory is not delivered either (scripts/deliver/exclude.txt).
"""

import re
from pathlib import Path

from licensing_api.repo.domain_event import EventType
from licensing_api.repo.participation_application import (
    APPLICATION_TRANSITIONS,
    ApplicationStatus,
)

_FLOWS = Path(__file__).parents[4] / 'product/context/flows'
_FLOW_06 = _FLOWS / '06-state-machines.md'
_FLOW_07 = _FLOWS / '07-domain-event-catalogue.md'


def _read_diagram_transitions() -> set[tuple[str, str]]:
    section = _FLOW_06.read_text().split('## Participation application')[1].split('\n## ')[0]
    diagram = section.split('```mermaid')[1].split('```')[0]
    return {
        (source, target)
        for source, target in re.findall(r'^\s*(\S+) --> (\S+?):?(?:\s|$)', diagram, re.MULTILINE)
        if '[*]' not in (source, target)
    }


def test_flow_06_has_exactly_the_coded_transitions():
    coded = {
        (source.value, target.value)
        for source, targets in APPLICATION_TRANSITIONS.items()
        for target in targets
    }

    assert _read_diagram_transitions() == coded


def test_every_status_is_reachable_in_flow_06():
    named = {status for edge in _read_diagram_transitions() for status in edge}

    assert named == {status.value for status in ApplicationStatus}


def _read_pilot_event_names() -> set[str]:
    """Event names in FLOW-07's pilot table; ``a.b`` / ``.c`` is shorthand for ``a.b`` and ``a.c``."""
    section = _FLOW_07.read_text().split('## Events the pilot builds')[1].split('\n## ')[0]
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


def test_event_types_match_the_flow_07_catalogue():
    assert {event.value for event in EventType} == _read_pilot_event_names()
