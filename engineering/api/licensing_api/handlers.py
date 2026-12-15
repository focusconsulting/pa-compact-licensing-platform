"""The list of event handlers the Worker runs.

When a handler is removed from this list, the Worker stops trying to run it for the events
still waiting for it, and marks each of those deliveries as never to be tried again
(ADR-0012). So remove a handler only once no events are waiting for it.
"""

from licensing_api.accounts import account_handlers
from licensing_api.events import Handler
from licensing_api.identity import IdentityProvider
from licensing_api.notifications.applications import APPLICATION_HANDLERS
from licensing_api.notifications.discipline import DISCIPLINE_HANDLERS
from licensing_api.notifications.privileges import PRIVILEGE_HANDLERS


def worker_handlers(
    staff_identity: IdentityProvider, pa_identity: IdentityProvider
) -> tuple[Handler, ...]:
    """Return every handler the Worker runs.

    The account handlers make their changes in the staff user pool, ``staff_identity``, and the
    PA user pool, ``pa_identity``.
    """
    return (
        *APPLICATION_HANDLERS,
        *PRIVILEGE_HANDLERS,
        *DISCIPLINE_HANDLERS,
        *account_handlers(staff_identity, pa_identity),
    )
