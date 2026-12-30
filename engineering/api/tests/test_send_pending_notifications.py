"""send_pending_notifications sends each queued email once over SMTP, retries a send that fails, and after repeated failures marks the notification failed. The SMTP server here is maildev, a local mail catcher."""

import asyncio
import logging
from datetime import UTC, datetime
from email.message import EmailMessage

import httpx
import pytest
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col, select

from licensing_api.config import Settings
from licensing_api.context import get_system_context
from licensing_api.notifications import sender
from licensing_api.notifications.render import (
    TEMPLATES_DIR,
    RenderedEmail,
    create_template_environment,
)
from licensing_api.notifications.sender import (
    MAX_ATTEMPTS,
    SMTP_TIMEOUT,
    send_pending_notifications,
)
from licensing_api.repo.notification import Notification, NotificationStatus, queue_notification
from tests.conftest import TEST_SETTINGS, get_received_emails
from tests.notification_helpers import TEST_TEMPLATES_DIR

_EXAMPLE_TEMPLATE_CONTEXT = {
    'state_name': 'Kansas',
    'practitioner_name': 'Avery Active',
    'application_id': 7,
}
# The context of an email that carries a code confirming a new email address.
_CONTEXT_WITH_A_CODE = {**_EXAMPLE_TEMPLATE_CONTEXT, 'code': '042917'}


@pytest.fixture(autouse=True)
def _add_the_test_template_to_the_sender(monkeypatch):
    """Make the sender load the ``example`` template in ``tests/email_templates`` as well as the real templates."""
    templates = create_template_environment((TEST_TEMPLATES_DIR, TEMPLATES_DIR))
    monkeypatch.setattr(sender, 'create_template_environment', lambda: templates)


async def _queue_notification(
    sessions: async_sessionmaker[AsyncSession],
    idempotency_key: str,
    *,
    template: str = 'example',
    recipient_email: str = 'avery@demo.example',
    context: dict[str, object] = _EXAMPLE_TEMPLATE_CONTEXT,
) -> None:
    """Queue one email as the system user and commit it."""
    async with sessions() as session, session.begin():
        await queue_notification(
            session,
            await get_system_context(session),
            template=template,
            recipient_email=recipient_email,
            context=context,
            idempotency_key=idempotency_key,
        )


async def _fetch_notifications(sessions: async_sessionmaker[AsyncSession]) -> list[Notification]:
    async with sessions() as session:
        statement = select(Notification).order_by(col(Notification.id))
        return list((await session.scalars(statement)).all())


async def _make_every_notification_due(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Set every notification's next attempt to now, so that a retry need not wait out its delay."""
    async with sessions() as session, session.begin():
        await session.execute(update(Notification).values(next_attempt_at=text('now()')))


def _get_recipient_addresses(maildev: httpx.Client) -> list[str]:
    return sorted(email['to'][0]['address'] for email in get_received_emails(maildev))


async def test_a_queued_email_is_sent_once_with_text_and_html(committed_sessions, maildev):
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', recipient_email='avery@demo.example'
    )

    assert await send_pending_notifications(committed_sessions, TEST_SETTINGS) == 1
    assert await send_pending_notifications(committed_sessions, TEST_SETTINGS) == 0

    [email] = get_received_emails(maildev)
    assert email['subject'] == '[LOCAL_DEV] Your application to Kansas was received'
    assert [to['address'] for to in email['to']] == ['avery@demo.example']
    assert [sent_from['address'] for sent_from in email['from']] == ['no-reply@licensing.localhost']
    assert 'Track it at http://localhost:3000/applications/7.' in email['text']
    assert 'href="http://localhost:3000/applications/7"' in email['html']
    [notification] = await _fetch_notifications(committed_sessions)
    assert (notification.status, notification.attempts) == (NotificationStatus.SENT, 1)
    assert notification.sent_at is not None


async def test_a_notification_queued_twice_with_one_idempotency_key_is_sent_once(
    committed_sessions, maildev
):
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', recipient_email='avery@demo.example'
    )
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', recipient_email='avery@demo.example'
    )

    assert await send_pending_notifications(committed_sessions, TEST_SETTINGS) == 1
    assert _get_recipient_addresses(maildev) == ['avery@demo.example']


async def test_two_senders_running_together_send_each_email_once(committed_sessions, maildev):
    for n in range(20):
        await _queue_notification(
            committed_sessions, f'event-{n}:tests.example', recipient_email=f'pa{n}@demo.example'
        )

    sent_by_each_sender = await asyncio.gather(
        send_pending_notifications(committed_sessions, TEST_SETTINGS),
        send_pending_notifications(committed_sessions, TEST_SETTINGS),
    )

    assert sum(sent_by_each_sender) == 20
    assert _get_recipient_addresses(maildev) == sorted(f'pa{n}@demo.example' for n in range(20))


async def test_one_call_sends_no_more_emails_than_its_batch_size(committed_sessions, maildev):
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', recipient_email='first@demo.example'
    )
    await _queue_notification(
        committed_sessions, 'event-2:tests.example', recipient_email='second@demo.example'
    )

    assert await send_pending_notifications(committed_sessions, TEST_SETTINGS, batch_size=1) == 1
    assert _get_recipient_addresses(maildev) == ['first@demo.example']

    assert await send_pending_notifications(committed_sessions, TEST_SETTINGS, batch_size=1) == 1
    assert _get_recipient_addresses(maildev) == ['first@demo.example', 'second@demo.example']


# Nothing listens on port 1, so every connection to this SMTP server is refused.
_SETTINGS_WITH_UNREACHABLE_SMTP = TEST_SETTINGS.model_copy(update={'smtp_port': 1})


async def test_a_failed_send_is_retried_only_after_its_delay(committed_sessions, maildev, caplog):
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', recipient_email='avery@demo.example'
    )

    with caplog.at_level(logging.WARNING, logger='licensing_api.notifications.sender'):
        assert (
            await send_pending_notifications(committed_sessions, _SETTINGS_WITH_UNREACHABLE_SMTP)
            == 0
        )
    [notification] = await _fetch_notifications(committed_sessions)
    assert (notification.status, notification.attempts) == (NotificationStatus.PENDING, 1)
    assert notification.last_error is not None
    assert notification.last_error.startswith('ConnectionRefusedError')
    assert notification.next_attempt_at > datetime.now(UTC)
    assert caplog.records[-1].__dict__['outcome'] == 'retrying'

    # The SMTP server can be reached again, but the delay has not passed.
    assert await send_pending_notifications(committed_sessions, TEST_SETTINGS) == 0
    assert _get_recipient_addresses(maildev) == []

    await _make_every_notification_due(committed_sessions)
    assert await send_pending_notifications(committed_sessions, TEST_SETTINGS) == 1
    assert _get_recipient_addresses(maildev) == ['avery@demo.example']
    [notification] = await _fetch_notifications(committed_sessions)
    assert (notification.status, notification.attempts) == (NotificationStatus.SENT, 2)


async def _fail_every_attempt_to_send(sessions: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(MAX_ATTEMPTS):
        await send_pending_notifications(sessions, _SETTINGS_WITH_UNREACHABLE_SMTP)
        await _make_every_notification_due(sessions)


async def test_a_notification_that_fails_max_attempts_times_is_marked_failed_and_not_tried_again(
    committed_sessions, maildev
):
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', recipient_email='avery@demo.example'
    )

    await _fail_every_attempt_to_send(committed_sessions)

    [notification] = await _fetch_notifications(committed_sessions)
    assert (notification.status, notification.attempts) == (NotificationStatus.FAILED, MAX_ATTEMPTS)
    # The notification is due and the SMTP server can be reached, but a failed one is not sent.
    assert await send_pending_notifications(committed_sessions, TEST_SETTINGS) == 0
    assert _get_recipient_addresses(maildev) == []


async def test_a_sent_notification_keeps_its_context_without_the_code(committed_sessions, maildev):
    """The code confirms a new email address, so it is removed from the stored notification once it is no longer needed to send the email."""
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', context=_CONTEXT_WITH_A_CODE
    )

    await send_pending_notifications(committed_sessions, TEST_SETTINGS)

    [notification] = await _fetch_notifications(committed_sessions)
    assert (notification.status, notification.context) == (
        NotificationStatus.SENT,
        _EXAMPLE_TEMPLATE_CONTEXT,
    )


async def test_a_notification_that_will_be_retried_keeps_the_code(committed_sessions):
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', context=_CONTEXT_WITH_A_CODE
    )

    await send_pending_notifications(committed_sessions, _SETTINGS_WITH_UNREACHABLE_SMTP)

    [notification] = await _fetch_notifications(committed_sessions)
    assert (notification.status, notification.context) == (
        NotificationStatus.PENDING,
        _CONTEXT_WITH_A_CODE,
    )


async def test_a_notification_that_fails_for_the_last_time_keeps_its_context_without_the_code(
    committed_sessions,
):
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', context=_CONTEXT_WITH_A_CODE
    )

    await _fail_every_attempt_to_send(committed_sessions)

    [notification] = await _fetch_notifications(committed_sessions)
    assert (notification.status, notification.context) == (
        NotificationStatus.FAILED,
        _EXAMPLE_TEMPLATE_CONTEXT,
    )


async def test_the_log_of_a_failed_notification_names_the_error_type_and_never_the_address(
    committed_sessions, caplog
):
    """An email address is personal information, and an SMTP error's text and traceback can quote it, so neither is logged."""
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', recipient_email='avery@demo.example'
    )

    with caplog.at_level(logging.WARNING, logger='licensing_api.notifications.sender'):
        await _fail_every_attempt_to_send(committed_sessions)

    last_record = caplog.records[-1]
    assert (
        last_record.levelname,
        last_record.getMessage(),
        last_record.__dict__['outcome'],
        last_record.__dict__['error_type'],
        last_record.exc_info,
    ) == ('ERROR', 'Notification failed', 'failed', 'ConnectionRefusedError', None)
    assert 'avery@demo.example' not in str(last_record.__dict__)


async def test_a_notification_with_an_invalid_address_fails_and_the_next_notification_is_still_sent(
    committed_sessions, maildev, caplog
):
    # The line break would add a Bcc header to the email, so Python's EmailMessage refuses the
    # address with a ValueError before anything is sent.
    address_with_a_line_break = 'a@demo.example\r\nBcc: x@demo.example'
    await _queue_notification(
        committed_sessions, 'event-1:tests.example', recipient_email=address_with_a_line_break
    )
    await _queue_notification(
        committed_sessions, 'event-2:tests.example', recipient_email='avery@demo.example'
    )

    with caplog.at_level(logging.WARNING, logger='licensing_api.notifications.sender'):
        assert await send_pending_notifications(committed_sessions, TEST_SETTINGS) == 1

    invalid, valid = await _fetch_notifications(committed_sessions)
    assert (invalid.status, invalid.attempts) == (NotificationStatus.PENDING, 1)
    assert invalid.last_error is not None and invalid.last_error.startswith('ValueError')
    assert valid.status == NotificationStatus.SENT
    assert _get_recipient_addresses(maildev) == ['avery@demo.example']
    [failure_record] = [r for r in caplog.records if r.name == 'licensing_api.notifications.sender']
    assert failure_record.__dict__['error_type'] == 'ValueError'


async def test_a_notification_whose_template_does_not_exist_is_not_sent_and_records_the_error(
    committed_sessions, maildev
):
    await _queue_notification(
        committed_sessions, 'event-1:tests.missing', template='no_such_template'
    )

    assert await send_pending_notifications(committed_sessions, TEST_SETTINGS) == 0

    [notification] = await _fetch_notifications(committed_sessions)
    assert notification.last_error is not None
    assert notification.last_error.startswith("TemplateNotFound: 'no_such_template.txt' not found")
    assert get_received_emails(maildev) == []


class _RecordingSmtp:
    """Stands in for the SMTP server of SES, the AWS email service, and records each call made to it.

    SES requires an encrypted connection (STARTTLS) and a login, which maildev does not offer.
    """

    calls: list[tuple[str, object]] = []

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.calls.append(('connect', (host, port, timeout)))

    def __enter__(self) -> '_RecordingSmtp':
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.calls.append(('quit', None))

    def starttls(self, context: object) -> None:
        self.calls.append(('starttls', None))

    def login(self, user: str, *credentials: str) -> None:
        self.calls.append(('login', user))

    def send_message(self, message: EmailMessage) -> None:
        self.calls.append(('send', message['To']))


def test_with_ses_settings_the_sender_starts_tls_and_logs_in_before_sending(monkeypatch):
    monkeypatch.setattr(sender.smtplib, 'SMTP', _RecordingSmtp)
    _RecordingSmtp.calls = []
    ses_settings = Settings(
        smtp_host='email-smtp.us-east-1.amazonaws.com',
        smtp_port=587,
        smtp_starttls=True,
        smtp_username='ses-smtp-user',
    )

    sender.send_email_over_smtp(
        ses_settings, 'avery@demo.example', RenderedEmail('Subject', 'Text', '<p>HTML</p>')
    )

    assert _RecordingSmtp.calls == [
        ('connect', ('email-smtp.us-east-1.amazonaws.com', 587, SMTP_TIMEOUT.total_seconds())),
        ('starttls', None),
        ('login', 'ses-smtp-user'),
        ('send', 'avery@demo.example'),
        ('quit', None),
    ]
