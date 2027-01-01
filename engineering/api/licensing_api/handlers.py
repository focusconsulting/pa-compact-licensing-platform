"""The list of event handlers the Worker runs.

When a handler is removed from this list, the Worker stops trying to run it for the events
still waiting for it, and marks each of those deliveries as never to be tried again
(ADR-0012). So remove a handler only once no events are waiting for it.
"""

from licensing_api.accounts import build_account_handlers
from licensing_api.credential_checks import build_credential_check_handlers
from licensing_api.events import Handler
from licensing_api.fsmb import FsmbClient
from licensing_api.identity import IdentityProvider
from licensing_api.nccpa import NccpaClient
from licensing_api.notifications.accounts import build_account_email_handlers
from licensing_api.notifications.applications import APPLICATION_HANDLERS
from licensing_api.notifications.discipline import DISCIPLINE_HANDLERS
from licensing_api.notifications.privileges import PRIVILEGE_HANDLERS


def build_worker_handlers(
    staff_identity: IdentityProvider,
    pa_identity: IdentityProvider,
    nccpa: NccpaClient,
    fsmb: FsmbClient,
) -> tuple[Handler, ...]:
    """Return every handler the Worker runs.

    The account handlers make their changes in the staff user pool, ``staff_identity``, and the
    PA user pool, ``pa_identity``, where the account email handlers also look up addresses.
    ``nccpa`` and ``fsmb`` are the clients the credential check handlers call NCCPA and FSMB
    through.
    """
    return (
        *APPLICATION_HANDLERS,
        *PRIVILEGE_HANDLERS,
        *DISCIPLINE_HANDLERS,
        *build_account_email_handlers(pa_identity),
        *build_account_handlers(staff_identity, pa_identity),
        *build_credential_check_handlers(nccpa, fsmb),
    )
