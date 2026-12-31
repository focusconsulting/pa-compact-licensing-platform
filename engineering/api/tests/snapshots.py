"""Snapshot files: text the code produces, such as a rendered email, saved in ``tests/snapshots/`` so that a change to it shows in the diff.

``UPDATE_SNAPSHOTS=1 just test`` rewrites the files.
"""

import os
from pathlib import Path

SNAPSHOTS_DIR = Path(__file__).parent / 'snapshots'


def assert_matches_snapshot(name: str, actual: str) -> None:
    """Assert that ``actual`` is the text saved in the snapshot file ``name``, or save it there when ``UPDATE_SNAPSHOTS`` is ``1``."""
    path = SNAPSHOTS_DIR / name
    if os.environ.get('UPDATE_SNAPSHOTS') == '1':
        path.write_text(actual)
        return
    assert path.exists(), f'No snapshot {name}; run with UPDATE_SNAPSHOTS=1 to write it'
    assert actual == path.read_text(), (
        f'{name} differs; run with UPDATE_SNAPSHOTS=1 if the change is intended'
    )
