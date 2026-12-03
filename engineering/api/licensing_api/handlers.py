"""The handlers the Worker runs.

When a handler is removed, the Worker gives up on the events still waiting for it and marks
them dead-lettered (ADR-0012), so a handler is removed only once no events are waiting for it.
"""

from licensing_api.events import Handler
from licensing_api.notifications.applications import APPLICATION_HANDLERS
from licensing_api.notifications.discipline import DISCIPLINE_HANDLERS
from licensing_api.notifications.privileges import PRIVILEGE_HANDLERS

HANDLERS: tuple[Handler, ...] = (*APPLICATION_HANDLERS, *PRIVILEGE_HANDLERS, *DISCIPLINE_HANDLERS)
