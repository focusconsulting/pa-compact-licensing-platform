"""``python -m staff_cli``: create staff accounts, change their grants, deactivate them, send their
invitation again, and reset their authenticator app, signed in as the person running it.

The person running the tool signs in once with ``staff login``, which asks for their email, password, and
authenticator code. The other commands use that sign-in until it expires.

``just staff ...`` and ``just user ...`` run it; ``engineering/docs/staff-accounts.md`` has examples.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import sys
from collections.abc import Callable, Sequence
from typing import Any

import httpx

from staff_cli import session
from staff_cli.client import ApiError, StaffApi
from staff_cli.settings import Settings
from staff_cli.sign_in import SignInError, sign_in

StaffCommand = Callable[[StaffApi, argparse.Namespace], dict[str, Any]]


def _create_staff_account(api: StaffApi, args: argparse.Namespace) -> dict[str, Any]:
    """Ask the API to create the account the arguments describe, and return the account."""
    body: dict[str, Any] = {
        'email': args.email,
        'given_name': args.given_name,
        'family_name': args.family_name,
        'grants': args.grant,
    }
    # Commission accounts have one role, so only a state account is sent one.
    if args.role is not None:
        body['role'] = args.role
    return api.send_staff_request('POST', api.get_staff_path(args.state), body)


def _replace_staff_grants(api: StaffApi, args: argparse.Namespace) -> dict[str, Any]:
    """Ask the API to replace the account's grants with those given, and return the account."""
    body = {'email': args.email, 'grants': args.grant}
    return api.send_staff_request('PUT', f'{api.get_staff_path(args.state)}/permissions', body)


def _deactivate_staff_account(api: StaffApi, args: argparse.Namespace) -> dict[str, Any]:
    """Ask the API to deactivate the account, and return the account."""
    return api.send_staff_request(
        'POST', f'{api.get_staff_path(args.state)}/deactivate', {'email': args.email}
    )


def _resend_staff_invitation(api: StaffApi, args: argparse.Namespace) -> dict[str, Any]:
    """Ask the API to email the person a new invitation, and return the account."""
    return api.send_staff_request(
        'POST', f'{api.get_staff_path(args.state)}/resend-invite', {'email': args.email}
    )


def _reset_staff_authenticator(api: StaffApi, args: argparse.Namespace) -> dict[str, Any]:
    """Ask the API to remove the person's authenticator app, and return the account."""
    return api.send_staff_request('POST', api.get_reset_mfa_path(args.state), {'email': args.email})


def _build_argument_parser() -> argparse.ArgumentParser:
    """Build the parser for the ``staff`` and ``user`` command groups."""
    parser = argparse.ArgumentParser(prog='python -m staff_cli')
    groups = parser.add_subparsers(dest='group', required=True)
    _add_staff_commands(
        groups.add_parser('staff', help='Create, change, and deactivate staff accounts')
    )
    _add_user_commands(groups.add_parser('user', help="Act on any staff member's sign-in"))
    return parser


def _add_staff_commands(staff: argparse.ArgumentParser) -> None:
    """Add the ``staff`` commands: login, logout, create, permit, deactivate, and resend-invite."""
    actions = staff.add_subparsers(dest='action', required=True)
    _add_sign_in_commands(actions)
    _add_create_command(actions)
    _add_grant_option(
        _add_staff_subcommand(
            actions, 'permit', _replace_staff_grants, "Replace the account's grants"
        )
    )
    _add_staff_subcommand(
        actions,
        'deactivate',
        _deactivate_staff_account,
        "Refuse the account's requests from now on",
    )
    _add_staff_subcommand(
        actions,
        'resend-invite',
        _resend_staff_invitation,
        'Email a new invitation to someone who has not signed in yet',
    )


def _add_sign_in_commands(actions: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``login`` and ``logout``, which take no arguments."""
    actions.add_parser(
        'login', help='Sign in once for the commands that follow, until the sign-in expires'
    ).set_defaults(handle=_log_in)
    actions.add_parser('logout', help='Forget the sign-in kept by login').set_defaults(
        handle=_log_out
    )


def _add_create_command(actions: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``create``, with the new account's role, names, and grants."""
    create = _add_staff_subcommand(
        actions, 'create', _create_staff_account, 'Create an account and email an invitation'
    )
    create.add_argument('--role', help='state_staff or state_admin; only with --state')
    create.add_argument('--given-name', required=True)
    create.add_argument('--family-name', required=True)
    _add_grant_option(create)


def _add_user_commands(user: argparse.ArgumentParser) -> None:
    """Add the ``user`` group's one command, ``reset-mfa``."""
    _add_staff_subcommand(
        user.add_subparsers(dest='action', required=True),
        'reset-mfa',
        _reset_staff_authenticator,
        'Make the person set up a new authenticator app at their next sign-in',
    )


def _add_staff_subcommand(
    actions: argparse._SubParsersAction[argparse.ArgumentParser],
    name: str,
    run: StaffCommand,
    help_text: str,
) -> argparse.ArgumentParser:
    """Add the command ``name``, which takes an email and ``--state``, calls ``run``, and prints the account ``run`` returns."""
    command = actions.add_parser(name, help=help_text)
    command.add_argument('email')
    command.add_argument(
        '--state', help='The state the account is in; leave out for a Commission account'
    )
    command.set_defaults(handle=_run_staff_command_and_print_account, run=run)
    return command


def _add_grant_option(command: argparse.ArgumentParser) -> None:
    """Add ``--grant`` to ``command``, which may be given several times."""
    command.add_argument(
        '--grant',
        action='append',
        default=[],
        help='A permission in the state (or for a Commission account); repeat for more than one',
    )


def _describe_staff_account(staff: dict[str, Any]) -> str:
    """Return the two lines printed for an account the API returned: who it is, and its grants."""
    where = f' in {staff["state_code"]}' if staff['state_code'] else ''
    status = 'active' if staff['is_active'] else 'deactivated'
    grants = ', '.join(staff['grants']) or 'none'
    return (
        f'{staff["email"]} ({staff["given_name"]} {staff["family_name"]}): '
        f'{staff["role"]}{where}, {status}\nGrants: {grants}'
    )


def main(argv: Sequence[str], transport: httpx.BaseTransport | None = None) -> int:
    """Run the command in ``argv``. Returns the process exit code: 0 when it succeeded.

    ``transport`` replaces the network, so tests can call the API in the same process.
    """
    args = _build_argument_parser().parse_args(argv)
    return args.handle(args, Settings(), transport)


def _log_in(
    args: argparse.Namespace, settings: Settings, transport: httpx.BaseTransport | None
) -> int:
    """Sign the person running the tool in and save the sign-in. Returns the exit code: 0 when it succeeded."""
    try:
        id_token = session.sign_in_and_save(settings, sign_in)
    except SignInError as error:
        print(error, file=sys.stderr)
        return 1
    print(session.describe_sign_in(id_token))
    return 0


def _log_out(
    args: argparse.Namespace, settings: Settings, transport: httpx.BaseTransport | None
) -> int:
    """Delete the saved sign-in, and say whether there was one. Returns the exit code 0."""
    print('Signed out.' if session.delete_saved_sign_in(settings) else 'You were not signed in.')
    return 0


def _run_staff_command_and_print_account(
    args: argparse.Namespace, settings: Settings, transport: httpx.BaseTransport | None
) -> int:
    """Call the API as the signed-in user with the command in ``args.run``, and print the account it returns.

    Returns the exit code: 0 when the API accepted the call, 1 when nobody is signed
    in, the API refused, or the API could not be reached.
    """
    try:
        id_token = session.load_saved_id_token(settings)
        with httpx.Client(
            base_url=settings.api_base_url,
            headers={'Authorization': f'Bearer {id_token}'},
            cookies=_build_site_access_cookie(settings),
            transport=transport,
            timeout=30,
        ) as http:
            staff = args.run(StaffApi(http), args)
    except (SignInError, ApiError) as error:
        print(error, file=sys.stderr)
        return 1
    except httpx.HTTPError as error:
        print(f'Could not reach the API at {settings.api_base_url}: {error}', file=sys.stderr)
        return 1
    print(_describe_staff_account(staff))
    return 0


def _build_site_access_cookie(settings: Settings) -> dict[str, str]:
    """Return the cookie a browser holds once it has the site password, or an empty dict when the environment has no site password.

    CloudFront requires the cookie on API calls where the environment has a site password
    (``site_access.tf`` in the infrastructure). Its value is the SHA-256 of the basic-auth
    header the browser sent with the password.
    """
    if not (settings.site_username and settings.site_password):
        return {}
    credentials = f'{settings.site_username}:{settings.site_password}'.encode()
    header = f'Basic {base64.b64encode(credentials).decode()}'
    return {'site-access': hashlib.sha256(header.encode()).hexdigest()}


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
