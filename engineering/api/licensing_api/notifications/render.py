"""Render an email from its template. Each template is a ``<name>.txt`` and a ``<name>.html`` file in ``templates/`` (ADR-0014).

The text file defines the ``subject`` and ``body`` blocks; the HTML file defines ``body``.
Both extend a base layout that, outside PROD, says the email comes from a test system.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from licensing_api.config import Settings

TEMPLATES_DIR = Path(__file__).parent / 'templates'
# Layouts the templates extend, never sent on their own: ``pa`` greets the PA, ``staff`` writes to a state or the Commission.
LAYOUTS = frozenset({'base', 'pa', 'staff'})


@dataclass(frozen=True)
class RenderedEmail:
    """An email ready to send."""

    subject: str
    text: str
    html: str


def create_template_environment(directories: Sequence[Path] = (TEMPLATES_DIR,)) -> Environment:
    """Build the Jinja environment that loads templates from ``directories``, taking each template from the first directory that has it.

    Values are HTML-escaped in ``.html`` templates, and a template that uses a value its
    context lacks raises an error rather than rendering a blank.
    """
    environment = Environment(
        loader=FileSystemLoader(directories),
        autoescape=select_autoescape(['html']),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
    )
    environment.filters['long_date'] = format_long_date
    environment.filters['dollars'] = format_dollars
    environment.filters['and_list'] = format_and_list
    return environment


def format_long_date(iso_date: str) -> str:
    """Format an ISO date string such as ``2027-12-31`` as ``December 31, 2027``.

    Templates use this as the ``long_date`` filter. It takes a string because a notification's
    context is stored as JSON, so dates arrive as ISO strings.
    """
    day = date.fromisoformat(iso_date)
    return f'{day:%B} {day.day}, {day.year}'


def format_dollars(cents: int) -> str:
    """Format an amount in cents such as ``123450`` as ``$1,234.50``. Templates use this as the ``dollars`` filter."""
    return f'${cents // 100:,}.{cents % 100:02d}'


def format_and_list(names: list[str]) -> str:
    """Join names as a sentence lists them: ``Kansas``, ``Kansas and Ohio``, ``Kansas, Ohio, and Utah``. Templates use this as the ``and_list`` filter."""
    if len(names) <= 2:
        return ' and '.join(names)
    return f'{", ".join(names[:-1])}, and {names[-1]}'


def list_template_names(directory: Path = TEMPLATES_DIR) -> list[str]:
    """Return the name of every template in ``directory`` that can be sent: each ``.txt`` file that is not a layout."""
    return sorted(path.stem for path in directory.glob('*.txt') if path.stem not in LAYOUTS)


def render_email(
    environment: Environment, template: str, context: Mapping[str, Any], settings: Settings
) -> RenderedEmail:
    """Render the template named ``template`` into an email's subject, text body, and HTML body.

    The template is filled with ``context`` plus the values every layout uses: the client's
    URL and the environment name. Outside PROD the subject starts with the environment name.

    Raises ``jinja2.TemplateError`` when the template is missing or ``context`` lacks a value it uses.
    """
    values = {
        **context,
        'client_base_url': settings.client_base_url.rstrip('/'),
        'environment': settings.environment,
    }
    text_template = environment.get_template(f'{template}.txt')
    subject = ''.join(text_template.blocks['subject'](text_template.new_context(values))).strip()
    if settings.environment != 'PROD':
        subject = f'[{settings.environment}] {subject}'
    return RenderedEmail(
        subject=subject,
        text=text_template.render(values),
        html=environment.get_template(f'{template}.html').render(values),
    )
