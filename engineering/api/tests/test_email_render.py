"""Email templates: subject, text, and HTML from one name, with a test-system banner outside PROD (ADR-0014)."""

from pathlib import Path

import pytest
from jinja2 import Environment, TemplateNotFound, UndefinedError

from licensing_api.notifications.preview import SAMPLE_CONTEXTS
from licensing_api.notifications.render import (
    TEMPLATES_DIR,
    create_template_environment,
    format_and_list,
    format_dollars,
    format_long_date,
    list_template_names,
    render_email,
)
from tests.conftest import TEST_SETTINGS
from tests.snapshots import assert_matches_snapshot

TEST_TEMPLATES_DIR = Path(__file__).parent / 'email_templates'

_EXAMPLE_CONTEXT = {
    'state_name': 'Kansas',
    'practitioner_name': 'Avery Active',
    'application_id': 7,
}


def _create_environment_with_the_test_template() -> Environment:
    """Return a template environment that loads the ``example`` template in ``tests/email_templates`` as well as the real templates and layouts."""
    return create_template_environment((TEST_TEMPLATES_DIR, TEMPLATES_DIR))


def test_every_template_has_a_sample_context():
    assert list_template_names() == sorted(SAMPLE_CONTEXTS)


@pytest.mark.parametrize('template', list_template_names())
def test_every_template_matches_its_snapshot(template):
    email = render_email(
        create_template_environment(), template, SAMPLE_CONTEXTS[template], TEST_SETTINGS
    )

    assert_matches_snapshot(f'{template}.subject.txt', email.subject + '\n')
    assert_matches_snapshot(f'{template}.txt', email.text)
    assert_matches_snapshot(f'{template}.html', email.html)


def test_list_template_names_returns_templates_and_leaves_out_layouts():
    """A layout, such as ``base``, is a file other templates extend. It lives beside them but is not an email that can be sent."""
    # The test directory holds one template and no layout.
    assert list_template_names(TEST_TEMPLATES_DIR) == ['example']
    # The real directory holds the layout ``base``.
    assert (TEMPLATES_DIR / 'base.txt').exists()
    assert 'base' not in list_template_names(TEMPLATES_DIR)


def test_outside_prod_the_subject_and_body_say_it_is_a_test_system():
    email = render_email(
        _create_environment_with_the_test_template(), 'example', _EXAMPLE_CONTEXT, TEST_SETTINGS
    )

    assert email.subject == '[LOCAL_DEV] Your application to Kansas was received'
    assert_matches_snapshot('example.txt', email.text)
    assert_matches_snapshot('example.html', email.html)


def test_in_prod_the_subject_and_body_do_not_say_it_is_a_test_system():
    prod = TEST_SETTINGS.model_copy(update={'environment': 'PROD'})

    email = render_email(
        _create_environment_with_the_test_template(), 'example', _EXAMPLE_CONTEXT, prod
    )

    assert email.subject == 'Your application to Kansas was received'
    assert 'test system' not in email.text
    assert 'test system' not in email.html


def test_a_trailing_slash_on_the_client_base_url_is_not_doubled_in_links():
    settings = TEST_SETTINGS.model_copy(update={'client_base_url': 'https://pa.example.gov/'})

    email = render_email(
        _create_environment_with_the_test_template(), 'example', _EXAMPLE_CONTEXT, settings
    )

    assert 'https://pa.example.gov/applications/7' in email.text
    assert 'href="https://pa.example.gov/applications/7"' in email.html


def test_values_are_escaped_in_html_but_not_in_text():
    context = {**_EXAMPLE_CONTEXT, 'practitioner_name': '<b>Avery</b> & Co'}

    email = render_email(
        _create_environment_with_the_test_template(), 'example', context, TEST_SETTINGS
    )

    assert 'Hello &lt;b&gt;Avery&lt;/b&gt; &amp; Co' in email.html
    assert 'Hello <b>Avery</b> & Co' in email.text


def test_a_missing_value_raises_rather_than_rendering_blank():
    with pytest.raises(UndefinedError, match='practitioner_name'):
        render_email(
            _create_environment_with_the_test_template(),
            'example',
            {'state_name': 'Kansas', 'application_id': 7},
            TEST_SETTINGS,
        )


def test_an_unknown_template_raises_template_not_found():
    with pytest.raises(TemplateNotFound):
        render_email(
            _create_environment_with_the_test_template(), 'no_such_template', {}, TEST_SETTINGS
        )


def test_format_long_date_writes_an_iso_date_as_month_day_year():
    assert format_long_date('2027-12-01') == 'December 1, 2027'


@pytest.mark.parametrize(
    ('cents', 'written'), [(5, '$0.05'), (10_000, '$100.00'), (123_450, '$1,234.50')]
)
def test_format_dollars_writes_cents_as_dollars_and_cents(cents, written):
    assert format_dollars(cents) == written


@pytest.mark.parametrize(
    ('names', 'written'),
    [
        (['Kansas'], 'Kansas'),
        (['Kansas', 'Ohio'], 'Kansas and Ohio'),
        (['Kansas', 'Ohio', 'Utah'], 'Kansas, Ohio, and Utah'),
    ],
)
def test_format_and_list_joins_names_as_a_sentence_lists_them(names, written):
    assert format_and_list(names) == written


def test_a_receipt_for_one_state_names_that_state_in_place_of_each_state():
    one_state = SAMPLE_CONTEXTS['payment_paid'] | {
        'remote_state_names': ['Oklahoma'],
        'fees': [{'description': 'Oklahoma Compact Privilege fee', 'amount_cents': 10_000}],
        'total_cents': 10_000,
    }

    email = render_email(create_template_environment(), 'payment_paid', one_state, TEST_SETTINGS)

    assert 'your Compact Privilege application in Oklahoma.' in email.text
    assert (
        'Don’t practice in Oklahoma until your Compact Privilege shows as active on your '
        'dashboard. Oklahoma will review your application'
    ) in email.text
    assert '<strong>Don’t practice</strong> in Oklahoma until' in email.html
