"""Event handlers: the functions the Worker runs when an event of a given type is stored."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.context import ChangeContext
from licensing_api.repo.base import DOTTED_NAME_PATTERN
from licensing_api.repo.domain_event import DomainEvent, EventType

HandlerFn = Callable[[AsyncSession, ChangeContext, DomainEvent], Awaitable[None]]


@dataclass(frozen=True)
class Handler:
    """A function the Worker runs for each event of the listed types.

    ``name`` identifies the handler in its ``domain_event_deliveries`` rows, so it must not
    change while they exist; it is never derived from the import path, which a rename would
    change.
    """

    name: str
    event_types: frozenset[EventType]
    run: HandlerFn


def handler(name: str, *event_types: EventType) -> Callable[[HandlerFn], Handler]:
    """Decorator that turns a function into a ``Handler`` named ``name`` for ``event_types``.

    The decorator adds the handler to no list: the Worker runs only the handlers that
    ``handlers.build_worker_handlers`` returns.
    """
    if not DOTTED_NAME_PATTERN.fullmatch(name):
        raise ValueError(
            f'Handler name {name!r} must be "<owning module>.<what it does>" in lower snake case'
        )
    if not event_types:
        raise ValueError(f'Handler {name!r} must handle at least one event type')

    def declare(run: HandlerFn) -> Handler:
        return Handler(name=name, event_types=frozenset(event_types), run=run)

    return declare


class HandlerRegistry:
    """The handlers the Worker runs, fixed when it is built."""

    def __init__(self, handlers: Iterable[Handler]) -> None:
        by_name: dict[str, Handler] = {}
        for declared in handlers:
            if declared.name in by_name:
                raise ValueError(f'Two handlers are named {declared.name!r}')
            by_name[declared.name] = declared
        self._handlers = tuple(by_name.values())

    def get_handlers_for_event(self, event_type: str) -> tuple[Handler, ...]:
        """Return the handlers that run for ``event_type``, in the order they were registered.

        ``event_type`` is the string stored on the event, so a stored event whose type has since
        been removed from ``EventType`` matches no handler.
        """
        return tuple(h for h in self._handlers if event_type in h.event_types)

    def get_handler_by_name(self, name: str) -> Handler | None:
        """Return the handler registered as ``name``, or None for one removed from the code."""
        return next((h for h in self._handlers if h.name == name), None)
