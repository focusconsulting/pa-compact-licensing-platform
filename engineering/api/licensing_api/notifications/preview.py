"""Send every email template, filled with sample data, so it can be checked in an inbox (maildev locally).

``just email-preview`` sends them all; name templates to send only those.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from licensing_api.config import Settings, settings
from licensing_api.notifications.render import (
    create_template_environment,
    list_template_names,
    render_email,
)
from licensing_api.notifications.sender import send_email_over_smtp

PREVIEW_RECIPIENT = 'preview@licensing.localhost'

# Sample values for every template, with the same keys the template's handler passes it.
_PA_CONTEXT: dict[str, object] = {'first_name': 'Avery', 'state_name': 'Kansas'}
_REMOTE_STATE_CONTEXT: dict[str, object] = {'first_name': 'Avery', 'remote_state_name': 'Oklahoma'}
_PRIVILEGE_CONTEXT: dict[str, object] = {
    'privilege_number': 'PA-OK-000042',
    'expires_on': '2027-12-31',
}
_ADVERSE_ACTION_CONTEXT: dict[str, object] = {
    'reporting_state_name': 'Oklahoma',
    'against_license': False,
    'is_emergency': False,
}
SAMPLE_CONTEXTS: dict[str, dict[str, object]] = {
    'welcome': {'first_name': 'Avery'},
    'email_change_code': {'first_name': 'Avery', 'code': '042917'},
    'email_change_requested_notice': {'first_name': 'Avery'},
    'email_change_address_in_use': {'first_name': None},
    'application_submitted': _PA_CONTEXT,
    'application_submitted_state': {
        'state_name': 'Kansas',
        'pa_name': 'Avery Sample',
        'applied_on': '2026-10-14',
        'application_id': '3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36',
    },
    'application_info_requested': _PA_CONTEXT | {'resubmit_by': '2026-12-13'},
    'application_resubmitted_state': {'state_name': 'Kansas'},
    'application_eligible': _PA_CONTEXT | {'applied_on': '2026-10-14', 'decided_on': '2026-10-20'},
    'application_denied': _PA_CONTEXT
    | {'decided_on': '2026-10-20', 'denial_reason': 'Does not hold current NCCPA certification'},
    'application_decided_commission': {'state_name': 'Kansas', 'eligible': False},
    'application_withdrawn': _PA_CONTEXT,
    'application_withdrawn_incomplete': _PA_CONTEXT | {'resubmit_by': '2026-12-13'},
    'application_withdrawn_state': {'state_name': 'Kansas'},
    'application_eligibility_withdrawn': _PA_CONTEXT,
    'application_eligibility_withdrawn_state': {
        'state_name': 'Kansas',
        'remote_state_name': 'Oklahoma',
    },
    'privilege_requested_state': {'remote_state_name': 'Oklahoma'},
    'payment_paid': {
        'first_name': 'Avery',
        'remote_state_names': ['Oklahoma', 'Missouri'],
        'paid_on': '2026-12-16',
        'payment_reference': '3c2b1a09-8f7e-4d6c-5b4a-39281706f5e4',
        'fees': [
            {'description': 'Oklahoma Compact Privilege fee', 'amount_cents': 10_000},
            {'description': 'PA Compact Administrative Fee (Oklahoma)', 'amount_cents': 2_500},
            {'description': 'Missouri Compact Privilege fee', 'amount_cents': 12_500},
            {'description': 'PA Compact Administrative Fee (Missouri)', 'amount_cents': 2_500},
        ],
        'total_cents': 27_500,
    },
    'privilege_issued': _REMOTE_STATE_CONTEXT | _PRIVILEGE_CONTEXT,
    'privilege_issued_staff': {'remote_state_name': 'Oklahoma'},
    'privilege_denied': _REMOTE_STATE_CONTEXT
    | {'denial_reason': 'Does not hold current NCCPA certification'},
    'privilege_denied_staff': {'remote_state_name': 'Oklahoma'},
    'privilege_deactivated': _REMOTE_STATE_CONTEXT
    | {'privilege_number': 'PA-OK-000042', 'note': 'Supervision agreement lapsed.'},
    'privilege_deactivated_state': {
        'remote_state_name': 'Oklahoma',
        'privilege_number': 'PA-OK-000042',
    },
    'privilege_expiring': _REMOTE_STATE_CONTEXT | _PRIVILEGE_CONTEXT,
    'privilege_expired': _REMOTE_STATE_CONTEXT | _PRIVILEGE_CONTEXT,
    'license_status_changed': _PA_CONTEXT | {'status': 'inactive'},
    'license_status_changed_state': {'state_name': 'Kansas', 'status': 'inactive'},
    'adverse_action_reported': _ADVERSE_ACTION_CONTEXT | {'first_name': 'Avery'},
    'adverse_action_reported_staff': _ADVERSE_ACTION_CONTEXT | {'is_emergency': True},
    'adverse_action_lifted': _ADVERSE_ACTION_CONTEXT | {'first_name': 'Avery'},
    'adverse_action_lifted_staff': _ADVERSE_ACTION_CONTEXT,
    'sii_flagged_state': {'reporting_state_name': 'Kansas'},
    'sii_closed_state': {'reporting_state_name': 'Kansas'},
}


def send_previews(settings: Settings, templates: Sequence[str], recipient: str) -> None:
    """Render each of ``templates`` with its sample context and send it to ``recipient``."""
    environment = create_template_environment()
    for template in templates:
        email = render_email(environment, template, SAMPLE_CONTEXTS[template], settings)
        send_email_over_smtp(settings, recipient, email)


def main(argv: Sequence[str]) -> int:
    """Send the templates named in ``argv``, or every one. Refuses in PROD, where it would send real email."""
    parser = argparse.ArgumentParser(prog='python -m licensing_api.notifications.preview')
    parser.add_argument('templates', nargs='*', choices=list_template_names(), metavar='template')
    parser.add_argument('--to', default=PREVIEW_RECIPIENT, help=f'default: {PREVIEW_RECIPIENT}')
    args = parser.parse_args(argv)
    if settings.environment == 'PROD':
        parser.error('previews are not sent in PROD')
    templates = args.templates or list_template_names()
    send_previews(settings, templates, args.to)
    print(f'Sent {len(templates)} preview emails to {args.to}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
