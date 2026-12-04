"""The permission matrix in the roles and permissions document, read into rows."""

import re
from dataclasses import dataclass
from pathlib import Path

from licensing_api.permissions import Role

ROLES_DOC = Path(__file__).parents[2] / 'docs/roles-and-permissions.md'


@dataclass(frozen=True)
class MatrixRow:
    """One row of the permission matrix: what the route family declares, and each role's cell."""

    index: int
    family: str
    namespace: str
    declares: tuple[str, ...]
    cells: dict[Role, str]


NAMESPACES = ('/me', '/public', '/states', '/commission', '/admin')


def _matrix() -> list[MatrixRow]:
    section = ROLES_DOC.read_text().split('## Permission matrix\n')[1].split('\n## ')[0]
    lines = [line for line in section.splitlines() if line.startswith('| ')][1:]
    rows: list[MatrixRow] = []
    namespace = ''
    for index, line in enumerate(lines):
        family, declares, _, *cells = (cell.strip() for cell in line.split('|')[1:-1])
        # A row with no path ("The private fields in those responses") continues the one above.
        namespace = next((n for n in NAMESPACES if f'`{n}' in family), namespace)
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


MATRIX = _matrix()
