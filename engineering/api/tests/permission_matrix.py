"""Reads the permission matrix, the table in ``engineering/docs/roles-and-permissions.md`` that says which role may call which routes, into rows that tests compare the code with."""

import re
from dataclasses import dataclass
from pathlib import Path

from licensing_api.permissions import Role

ROLES_DOC_PATH = Path(__file__).parents[2] / 'docs/roles-and-permissions.md'


@dataclass(frozen=True)
class MatrixRow:
    """One row of the permission matrix.

    ``family`` is the row's first cell, which names a group of routes, and ``namespace`` the
    URL prefix those routes are under. ``declares`` holds the names in the row's second cell:
    ``require`` or ``public``, and any permission. ``cells`` holds the text of each role's cell.
    """

    index: int
    family: str
    namespace: str
    declares: tuple[str, ...]
    cells: dict[Role, str]


# The URL prefixes, after ``/api``, that the matrix groups routes under.
NAMESPACES = ('/me', '/public', '/states', '/commission', '/admin')


def _read_permission_matrix() -> list[MatrixRow]:
    """Return the rows of the table under "Permission matrix" in the roles document, in the order the document lists them."""
    section = ROLES_DOC_PATH.read_text().split('## Permission matrix\n')[1].split('\n## ')[0]
    lines = [line for line in section.splitlines() if line.startswith('| ')][1:]
    rows: list[MatrixRow] = []
    namespace = ''
    for index, line in enumerate(lines):
        family, declares, _, *cells = (cell.strip() for cell in line.split('|')[1:-1])
        # A row with no path ("The private fields in those responses") continues the one above.
        namespace = next((n for n in NAMESPACES if f'`{n}' in family), namespace)
        # ``st`` is the document's placeholder for a state code, as in "`read_private` in `st`", not a permission.
        names = tuple(n for n in re.findall(r'`([a-z_]+)', declares) if n != 'st')
        public_cell = cells[0] if names == ('public',) else None
        rows.append(
            MatrixRow(
                index=index,
                family=family,
                namespace=namespace,
                declares=names,
                cells={role: public_cell or cell for role, cell in zip(Role, cells, strict=True)},
            )
        )
    return rows


PERMISSION_MATRIX = _read_permission_matrix()
