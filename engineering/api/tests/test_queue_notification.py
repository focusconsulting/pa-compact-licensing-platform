"""queue_notification() queues an email once per idempotency key."""

from sqlalchemy import func, select
from sqlmodel import col

from licensing_api.context import get_system_context
from licensing_api.repo.notification import Notification, NotificationStatus, queue_notification
from tests.factories import get_system_user_id, make_user


async def test_queue_notification_stores_a_pending_email_created_by_the_acting_user(db_session):
    recipient = await make_user(db_session, role='licensee')

    queued = await queue_notification(
        db_session,
        await get_system_context(db_session, 'req-5'),
        template='privilege_issued',
        recipient_email=recipient.email,
        recipient_user_id=recipient.id,
        context={'privilege_number': 'PA-KS-000001'},
        idempotency_key='privilege.issued:1:notifications.send_privilege_issued',
    )

    assert queued.model_dump(
        include={
            'status',
            'template',
            'recipient_email',
            'recipient_user_id',
            'context',
            'created_by',
            'sent_at',
        }
    ) == {
        'status': NotificationStatus.PENDING,
        'template': 'privilege_issued',
        'recipient_email': recipient.email,
        'recipient_user_id': recipient.id,
        'context': {'privilege_number': 'PA-KS-000001'},
        'created_by': await get_system_user_id(db_session),
        'sent_at': None,
    }


async def test_a_repeated_idempotency_key_queues_nothing_and_returns_the_first_notification(
    db_session,
):
    repeated_key = 'practitioner.registered:7:notifications.send_welcome'
    first = await queue_notification(
        db_session,
        await get_system_context(db_session),
        template='welcome',
        recipient_email='pa@example.com',
        context={},
        idempotency_key=repeated_key,
    )

    second = await queue_notification(
        db_session,
        await get_system_context(db_session),
        template='welcome',
        recipient_email='changed@example.com',
        context={'ignored': True},
        idempotency_key=repeated_key,
    )

    assert second.model_dump(include={'id', 'recipient_email', 'context'}) == {
        'id': first.id,
        'recipient_email': 'pa@example.com',
        'context': {},
    }
    stored_with_the_key = await db_session.scalar(
        select(func.count())
        .select_from(Notification)
        .where(col(Notification.idempotency_key) == repeated_key)
    )
    assert stored_with_the_key == 1
