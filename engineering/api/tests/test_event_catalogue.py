"""Every event type has a consumer and a test (constitution Principle VI)."""

from pathlib import Path

from licensing_api.config import UserPool
from licensing_api.fsmb import create_fsmb_client
from licensing_api.handlers import worker_handlers
from licensing_api.identity import create_identity_provider
from licensing_api.nccpa import create_nccpa_client
from licensing_api.repo.domain_event import EventType
from tests.conftest import TEST_SETTINGS

# The event types no Worker handler acts on, each with what acts on it instead. Only a new type
# without a handler is added here; a type with a handler needs no entry.
_EVENT_TYPES_WITH_NO_HANDLER = {
    EventType.PRACTITIONER_PROFILE_CHANGED: 'the change is copied to every state the PA is in',
    EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED: 'the verification code is sent',
    EventType.QUALIFYING_LICENSE_RECORDED: 'history only',
    EventType.QUALIFYING_LICENSE_RENEWED: 'history only',
    EventType.DOCUMENT_UPLOADED: 'history only',
    EventType.DOCUMENT_SCANNED: 'history only',
    EventType.STATE_CONFIGURED: 'history only',
    EventType.STATE_WENT_LIVE: 'history only',
    EventType.COMPACT_FEE_SET: 'history only',
    EventType.PAYMENT_INITIATED: 'history only',
    EventType.PRIVILEGE_WITHDRAWN: 'history only',
    EventType.PAYMENT_PAID: 'history only; privilege.requested sends the receipt',
    EventType.PAYMENT_EXPIRED: 'history only',
}


def test_every_event_type_has_a_handler_or_is_listed_with_what_acts_on_it_instead():
    """Fails when an event type is added and nothing acts on it, so that an event is never emitted and then forgotten."""
    handlers = worker_handlers(
        create_identity_provider(TEST_SETTINGS, UserPool.STAFF),
        create_identity_provider(TEST_SETTINGS, UserPool.PA),
        create_nccpa_client(TEST_SETTINGS),
        create_fsmb_client(TEST_SETTINGS),
    )
    handled = {event_type for declared in handlers for event_type in declared.event_types}

    assert set(EventType) - handled == set(_EVENT_TYPES_WITH_NO_HANDLER)


def test_every_handled_event_type_is_named_in_a_test():
    """Fails when a handled event type appears in no other test file, which means no test runs its handler.

    It reads the test files' text because coverage cannot show this: one handler can serve
    several event types, and is fully covered when only one of them is tested.
    """
    this_file = Path(__file__)
    other_test_files = '\n'.join(
        path.read_text() for path in this_file.parent.glob('test_*.py') if path != this_file
    )

    event_types_named_in_no_test = [
        event_type.name
        for event_type in EventType
        if event_type not in _EVENT_TYPES_WITH_NO_HANDLER
        and f'EventType.{event_type.name}' not in other_test_files
    ]

    assert event_types_named_in_no_test == []
