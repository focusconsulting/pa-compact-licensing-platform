"""The roles and permissions document matches ``ROLE_PERMISSIONS`` and ``Permission``."""

import re
from pathlib import Path

from licensing_api.permissions import ROLE_PERMISSIONS, Permission

_ROLES_DOC = Path(__file__).parents[3] / 'docs/roles-and-permissions.md'


def _doc_table(heading: str) -> dict[str, list[str]]:
    """The rows under ``## heading``: each row's first-column code name to its other code names."""
    section = _ROLES_DOC.read_text().split(f'## {heading}\n')[1].split('\n## ')[0]
    rows = (line.split('|')[1:-1] for line in section.splitlines() if line.startswith('| `'))
    return {
        re.findall(r'`([a-z_]+)`', cells[0])[0]: re.findall(r'`([a-z_]+)`', cells[-1])
        for cells in rows
    }


def test_the_roles_doc_matches_role_permissions():
    documented = {role: set(held) for role, held in _doc_table('Roles').items()}
    assert documented == {
        role.value: {p.value for p in held} for role, held in ROLE_PERMISSIONS.items()
    }


def test_the_roles_doc_describes_every_permission():
    assert set(_doc_table('Permissions')) == {permission.value for permission in Permission}
