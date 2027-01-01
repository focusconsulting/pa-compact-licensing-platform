"""Field shapes several routes share."""

from typing import Annotated

from fastapi import Path
from pydantic import AfterValidator, Field, StringConstraints

StateCode = Annotated[str, Field(pattern=r'^[A-Z]{2}$', description='Two-letter state code')]
# The state in a route's path, such as `KS` in `/states/KS/settings`. Either case is accepted, and
# the route receives it in capitals.
StateCodeInPath = Annotated[
    str,
    Path(pattern=r'^[A-Za-z]{2}$', description='Two-letter state code'),
    AfterValidator(str.upper),
]
# An email address in a request body, trimmed and lowercased, so one address is never stored under
# two capitalisations. The pattern is a plain check, not full address validation.
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=254, pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$'
    ),
]
# A person's given or family name in a request body, trimmed.
PersonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
