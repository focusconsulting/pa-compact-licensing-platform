"""The ``just email-preview`` command, which sends every email template, filled with sample data, to the local mail server (maildev) so a person can look at each one."""

import pytest

from licensing_api.notifications import preview
from licensing_api.notifications.preview import PREVIEW_RECIPIENT, main
from licensing_api.notifications.render import list_template_names
from tests.conftest import TEST_SETTINGS, get_received_emails


@pytest.fixture(autouse=True)
def _use_test_settings(monkeypatch):
    """Make the command read ``TEST_SETTINGS``, which send to the local mail server."""
    monkeypatch.setattr(preview, 'settings', TEST_SETTINGS)


def test_with_no_names_every_template_is_sent_to_the_preview_mailbox(maildev, capsys):
    assert main([]) == 0

    emails = get_received_emails(maildev)
    assert len(emails) == len(list_template_names())
    assert {to['address'] for email in emails for to in email['to']} == {PREVIEW_RECIPIENT}
    assert '[LOCAL_DEV] Your PA Compact account is ready' in {email['subject'] for email in emails}
    assert capsys.readouterr().out == (
        f'Sent {len(list_template_names())} preview emails to {PREVIEW_RECIPIENT}\n'
    )


def test_named_templates_are_sent_to_the_address_given_with_to(maildev):
    assert main(['welcome', 'privilege_issued', '--to', 'qa@demo.example']) == 0

    emails = get_received_emails(maildev)
    assert sorted(email['subject'] for email in emails) == [
        '[LOCAL_DEV] Your PA Compact account is ready',
        '[LOCAL_DEV] Your privilege to practice in Oklahoma is active',
    ]
    assert {to['address'] for email in emails for to in email['to']} == {'qa@demo.example'}


def test_an_unknown_template_name_exits_with_a_usage_error_and_sends_nothing(maildev, capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(['no_such_template'])

    # 2 is the exit code argparse gives a command line it cannot use.
    assert exit_info.value.code == 2
    assert "argument template: invalid choice: 'no_such_template'" in capsys.readouterr().err
    assert get_received_emails(maildev) == []


def test_in_prod_the_command_exits_with_an_error_and_sends_nothing(monkeypatch, maildev, capsys):
    monkeypatch.setattr(
        preview, 'settings', TEST_SETTINGS.model_copy(update={'environment': 'PROD'})
    )

    with pytest.raises(SystemExit) as exit_info:
        main([])

    # The command reports the refusal as a usage error, whose exit code is 2.
    assert exit_info.value.code == 2
    assert 'error: previews are not sent in PROD' in capsys.readouterr().err
    assert get_received_emails(maildev) == []
