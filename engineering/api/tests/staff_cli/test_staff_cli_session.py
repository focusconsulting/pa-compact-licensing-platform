"""Signing in once with ``staff login`` for the commands that follow, and ``staff logout``."""

from datetime import datetime

import httpx
import jwt
import pytest

from staff_cli import __main__ as cli
from staff_cli.settings import Settings
from staff_cli.sign_in import SignInError

_DEACTIVATED_ACCOUNT_RESPONSE = {
    'email': 'jo@example.com',
    'given_name': 'Jo',
    'family_name': 'Smith',
    'role': 'compact_admin',
    'state_code': None,
    'is_active': False,
    'grants': [],
}
_LOG_IN_FIRST_MESSAGE = (
    'You are not signed in, or your sign-in has expired. Run `just staff login` first, '
    'or `just env=<environment> staff login` for a deployed environment.\n'
)
# A hash of a fake password used only in these tests, not a real credential: the SHA-256 of the
# basic-auth header for pacompact:a-site-password, which is the cookie value CloudFront checks for.
_SITE_COOKIE_VALUE = 'ce3ad600c2edd40627847b73f6c2c63b3153b432c67eaeace7b37b1c30c18bd8'


def _log_in_as(monkeypatch, id_token: str) -> int:
    """Runs ``staff login`` with the prompts answered by a sign-in that returns ``id_token``."""
    monkeypatch.setattr(cli, 'sign_in', lambda settings: id_token)
    return cli.main(['staff', 'login'])


def _deactivate_against_a_stand_in_api() -> tuple[int, list[str]]:
    """Runs a command against a stand-in API. Returns its exit code and the tokens the API was sent."""
    sent: list[str] = []

    def _api(request: httpx.Request) -> httpx.Response:
        sent.append(request.headers['Authorization'].removeprefix('Bearer '))
        return httpx.Response(200, json={'data': _DEACTIVATED_ACCOUNT_RESPONSE})

    exit_code = cli.main(
        ['staff', 'deactivate', 'jo@example.com'], transport=httpx.MockTransport(_api)
    )
    return exit_code, sent


def test_login_prints_who_is_signed_in_and_until_when(monkeypatch, unsigned_id_token, capsys):
    id_token = unsigned_id_token()

    assert _log_in_as(monkeypatch, id_token) == 0

    until = datetime.fromtimestamp(jwt.decode(id_token, options={'verify_signature': False})['exp'])
    assert (
        capsys.readouterr().out == f'Signed in as ops@example.com until {until:%Y-%m-%d %H:%M}.\n'
    )


def test_after_login_each_command_sends_the_saved_sign_in(monkeypatch, unsigned_id_token):
    id_token = unsigned_id_token()
    _log_in_as(monkeypatch, id_token)

    assert _deactivate_against_a_stand_in_api() == (0, [id_token])
    assert _deactivate_against_a_stand_in_api() == (0, [id_token])


def test_a_command_without_a_saved_sign_in_says_to_log_in_and_calls_nothing(capsys):
    exit_code = cli.main(
        ['staff', 'deactivate', 'jo@example.com'],
        transport=httpx.MockTransport(lambda request: pytest.fail('The API was called')),
    )

    assert exit_code == 1
    assert capsys.readouterr().err == _LOG_IN_FIRST_MESSAGE


@pytest.mark.parametrize('seconds_left', [-10, 30], ids=['expired', 'expiring_within_a_minute'])
def test_a_saved_sign_in_that_has_expired_or_is_about_to_says_to_log_in_again(
    save_sign_in, unsigned_id_token, capsys, seconds_left
):
    save_sign_in(unsigned_id_token(seconds_left))

    assert _deactivate_against_a_stand_in_api() == (1, [])
    assert capsys.readouterr().err == _LOG_IN_FIRST_MESSAGE


def test_a_saved_file_that_is_not_a_token_says_to_log_in_again(save_sign_in, capsys):
    save_sign_in('not a token')

    assert _deactivate_against_a_stand_in_api() == (1, [])
    assert capsys.readouterr().err == _LOG_IN_FIRST_MESSAGE


def test_the_saved_sign_in_is_readable_only_by_the_operator(
    save_sign_in, unsigned_id_token, session_directory
):
    save_sign_in(unsigned_id_token())

    saved = next(session_directory.iterdir())
    assert (session_directory.stat().st_mode & 0o777, saved.stat().st_mode & 0o777) == (
        0o700,
        0o600,
    )


def test_login_narrows_the_permissions_of_a_saved_file_others_could_read(
    monkeypatch, save_sign_in, unsigned_id_token, session_directory
):
    save_sign_in(unsigned_id_token())
    saved = next(session_directory.iterdir())
    saved.chmod(0o644)

    _log_in_as(monkeypatch, unsigned_id_token())

    assert saved.stat().st_mode & 0o777 == 0o600


def test_login_replaces_a_saved_sign_in_that_is_still_valid(
    monkeypatch, save_sign_in, unsigned_id_token
):
    save_sign_in(unsigned_id_token(seconds_left=3600))
    second = unsigned_id_token(seconds_left=1800)

    _log_in_as(monkeypatch, second)

    assert _deactivate_against_a_stand_in_api() == (0, [second])


def test_a_sign_in_saved_for_one_user_pool_is_not_used_for_another(
    monkeypatch, save_sign_in, unsigned_id_token
):
    monkeypatch.setenv('COGNITO_USER_POOL_ID', 'local_licensing')
    save_sign_in(unsigned_id_token())
    monkeypatch.setenv('COGNITO_USER_POOL_ID', 'us-east-1_staging')

    assert _deactivate_against_a_stand_in_api() == (1, [])


def test_without_a_cache_directory_set_the_sign_in_is_saved_under_the_home_directory(
    monkeypatch, unsigned_id_token, tmp_path
):
    monkeypatch.delenv('XDG_CACHE_HOME')
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('COGNITO_USER_POOL_ID', 'local_licensing')
    id_token = unsigned_id_token()

    _log_in_as(monkeypatch, id_token)

    assert (tmp_path / '.cache/pa-compact-staff/local_licensing.token').read_text() == id_token


def test_a_failed_login_prints_the_reason_and_saves_nothing(monkeypatch, capsys, session_directory):
    def _fail(settings: Settings) -> str:
        raise SignInError('Sign-in failed: Incorrect username or password.')

    monkeypatch.setattr(cli, 'sign_in', _fail)

    assert cli.main(['staff', 'login']) == 1
    assert capsys.readouterr().err == 'Sign-in failed: Incorrect username or password.\n'
    assert not session_directory.exists()


def test_logout_forgets_the_saved_sign_in(save_sign_in, unsigned_id_token, capsys):
    save_sign_in(unsigned_id_token())

    assert cli.main(['staff', 'logout']) == 0

    assert capsys.readouterr().out == 'Signed out.\n'
    assert _deactivate_against_a_stand_in_api() == (1, [])


def test_logout_without_a_saved_sign_in_says_so(capsys):
    assert cli.main(['staff', 'logout']) == 0
    assert capsys.readouterr().out == 'You were not signed in.\n'


def _cookie_headers_sent_with_a_command(monkeypatch, unsigned_id_token) -> list[str | None]:
    """Runs a command signed in, and returns the Cookie header of each request the API was sent."""
    _log_in_as(monkeypatch, unsigned_id_token())
    sent: list[str | None] = []

    def _api(request: httpx.Request) -> httpx.Response:
        sent.append(request.headers.get('Cookie'))
        return httpx.Response(200, json={'data': _DEACTIVATED_ACCOUNT_RESPONSE})

    cli.main(['staff', 'deactivate', 'jo@example.com'], transport=httpx.MockTransport(_api))
    return sent


def test_with_a_site_password_each_api_call_sends_the_cookie_a_browser_would_hold(
    monkeypatch, unsigned_id_token
):
    monkeypatch.setenv('SITE_USERNAME', 'pacompact')
    monkeypatch.setenv('SITE_PASSWORD', 'a-site-password')

    assert _cookie_headers_sent_with_a_command(monkeypatch, unsigned_id_token) == [
        f'site-access={_SITE_COOKIE_VALUE}'
    ]


@pytest.mark.parametrize(
    'variables',
    [{}, {'SITE_USERNAME': 'pacompact'}, {'SITE_PASSWORD': 'a-site-password'}],
    ids=['neither', 'username_only', 'password_only'],
)
def test_without_both_a_site_username_and_password_no_cookie_is_sent(
    monkeypatch, unsigned_id_token, variables
):
    monkeypatch.delenv('SITE_USERNAME', raising=False)
    monkeypatch.delenv('SITE_PASSWORD', raising=False)
    for name, value in variables.items():
        monkeypatch.setenv(name, value)

    assert _cookie_headers_sent_with_a_command(monkeypatch, unsigned_id_token) == [None]
