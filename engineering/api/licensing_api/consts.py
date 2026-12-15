"""Field shapes several routes share."""

from typing import Annotated

from fastapi import Path
from pydantic import Field

StateCode = Annotated[str, Field(pattern=r'^[A-Z]{2}$', description='Two-letter state code')]
# The state in a route's path, such as `KS` in `/states/KS/settings`. Either case is accepted; routes compare it in capitals.
StateCodeInPath = Annotated[
    str, Path(pattern=r'^[A-Za-z]{2}$', description='Two-letter state code')
]
