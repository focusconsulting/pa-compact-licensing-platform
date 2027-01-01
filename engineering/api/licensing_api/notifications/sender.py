"""Send the emails waiting in the ``notifications`` table over SMTP: to maildev locally, and through SES's SMTP interface in AWS (ADR-0014)."""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
import time
from datetime import timedelta
from email.message import EmailMessage
from typing import Any

from jinja2 import Environment
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col, select

from licensing_api.config import Settings
from licensing_api.context import get_system_context
from licensing_api.notifications.render import (
    RenderedEmail,
    create_template_environment,
    render_email,
)
from licensing_api.repo.notification import Notification, NotificationStatus

logger = logging.getLogger(__name__)

# A notification that fails this many times is marked failed and alarmed on.
MAX_ATTEMPTS = 5
# The delay doubles after each failure: 30 s, 1 min, 2 min, 4 min.
FIRST_RETRY_DELAY = timedelta(seconds=30)
SMTP_TIMEOUT = timedelta(seconds=30)
_MAX_ERROR_LENGTH = 2000
# Values an email carries that would let whoever reads them act as its recipient, such as the code
# that confirms a new email address. They are removed from the notification once it is sent or
# has failed for the last time, so the database does not keep them.
_CONTEXT_KEYS_REMOVED_ONCE_DONE = frozenset({'code'})


async def send_pending_notifications(
    session_factory: async_sessionmaker[AsyncSession], settings: Settings, *, batch_size: int = 100
) -> int:
    """Send up to ``batch_size`` due notifications, each in its own transaction. Returns the number sent.

    Each row is locked while it is sent, and a Worker skips rows another Worker has locked, so
    two Workers never send the same one. A failure is retried after a growing delay, then
    marked ``failed``. An email can be sent twice: if the commit after a successful send fails,
    the email goes again on the next attempt.
    """
    environment = create_template_environment()
    sent = 0
    for _ in range(batch_size):
        outcome = await _send_next_due_notification(session_factory, settings, environment)
        if outcome is None:
            break
        sent += outcome
    return sent


async def _send_next_due_notification(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    environment: Environment,
) -> bool | None:
    """Send the next notification that is due, and record the result on its row.

    Returns True when the email was sent, False when sending failed, and None when no
    notification is due.
    """
    async with session_factory() as session, session.begin():
        due = (
            select(Notification)
            .where(
                col(Notification.status) == NotificationStatus.PENDING,
                col(Notification.next_attempt_at) <= func.now(),
            )
            .order_by(col(Notification.next_attempt_at))
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        notification = (await session.scalars(due)).one_or_none()
        if notification is None:
            return None
        ctx = await get_system_context(session)
        # Logs name the template and the notification's ID only, because the address is
        # personal information.
        log = {'notification_id': str(notification.public_id), 'template': notification.template}
        # Logs carry no exception text or traceback, because SMTP errors quote the address. The
        # notification's last_error column keeps the text.
        attempts = notification.attempts + 1
        started = time.monotonic()
        try:
            email = render_email(environment, notification.template, notification.context, settings)
            await asyncio.to_thread(
                send_email_over_smtp, settings, notification.recipient_email, email
            )
        # Catches every exception, not only SMTP and template errors. A notification that can
        # never be sent, such as one whose address EmailMessage rejects, is then recorded as
        # failed, and the Worker goes on to the next one instead of crashing each time it starts.
        except Exception as error:
            failure = {
                'attempts': attempts,
                'last_error': f'{type(error).__name__}: {error}'[:_MAX_ERROR_LENGTH],
                'updated_by': ctx.user_id,
            }
            if attempts >= MAX_ATTEMPTS:
                await _update_notification(
                    session,
                    notification,
                    **failure,
                    status=NotificationStatus.FAILED,
                    context=_remove_secrets_from_context(notification.context),
                )
                logger.error(
                    'Notification failed',
                    extra={**log, **_error_log_fields(error, attempts), 'outcome': 'failed'},
                )
            else:
                delay = FIRST_RETRY_DELAY * 2 ** (attempts - 1)
                await _update_notification(
                    session, notification, **failure, next_attempt_at=func.now() + delay
                )
                logger.warning(
                    'Notification send failed; will retry',
                    extra={**log, **_error_log_fields(error, attempts), 'outcome': 'retrying'},
                )
            return False

        await _update_notification(
            session,
            notification,
            attempts=attempts,
            status=NotificationStatus.SENT,
            sent_at=func.now(),
            context=_remove_secrets_from_context(notification.context),
            last_error=None,
            updated_by=ctx.user_id,
        )
        duration_ms = round((time.monotonic() - started) * 1000)
        logger.info(
            'Notification sent', extra={**log, 'outcome': 'sent', 'duration_ms': duration_ms}
        )
        return True


def _remove_secrets_from_context(context: dict[str, Any]) -> dict[str, Any]:
    """Return ``context``, the values an email was rendered with, without those that must not stay stored once it is sent, such as a confirmation code."""
    return {
        key: value for key, value in context.items() if key not in _CONTEXT_KEYS_REMOVED_ONCE_DONE
    }


def _error_log_fields(error: Exception, attempts: int) -> dict[str, object]:
    """Return the log fields for a failed send: the attempt count and the error's type, never its text."""
    return {'attempts': attempts, 'error_type': type(error).__name__}


def send_email_over_smtp(settings: Settings, recipient: str, email: RenderedEmail) -> None:
    """Send one email to ``recipient`` over SMTP.

    This blocks until the SMTP server answers, so the Worker calls it in a thread.
    """
    message = EmailMessage()
    message['Subject'] = email.subject
    message['From'] = settings.email_from_address
    message['To'] = recipient
    message.set_content(email.text)
    message.add_alternative(email.html, subtype='html')
    with smtplib.SMTP(
        settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT.total_seconds()
    ) as smtp:
        if settings.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)


async def _update_notification(
    session: AsyncSession, notification: Notification, **values: object
) -> None:
    await session.execute(
        update(Notification).where(col(Notification.id) == notification.id).values(**values)
    )
