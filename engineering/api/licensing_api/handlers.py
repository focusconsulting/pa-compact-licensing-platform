"""The list of event handlers the Worker runs.

When a handler is removed from this list, the Worker stops trying to run it for the events
still waiting for it, and marks each of those deliveries as never to be tried again
(ADR-0012). So remove a handler only once no events are waiting for it.
"""

from licensing_api.events import Handler
from licensing_api.notifications.applications import APPLICATION_HANDLERS
from licensing_api.notifications.discipline import DISCIPLINE_HANDLERS
from licensing_api.notifications.privileges import PRIVILEGE_HANDLERS

HANDLERS: tuple[Handler, ...] = (*APPLICATION_HANDLERS, *PRIVILEGE_HANDLERS, *DISCIPLINE_HANDLERS)
