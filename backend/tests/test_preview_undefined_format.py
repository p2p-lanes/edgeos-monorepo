"""Live preview must tolerate format specs on variables that have no value.

The preview renders with ``PreservingUndefined`` so missing variables show up
as ``{{ name }}`` placeholders. ``str.format`` with a format spec
(``"{:.2f}".format(amount)``) calls ``__format__`` on the undefined value,
which used to raise ``TypeError`` and turn the preview into a 500.
"""

import pytest
from jinja2.sandbox import SandboxedEnvironment

from app.services.email.service import get_email_service
from app.services.email.templates import PreservingUndefined


def _render(source: str, **context) -> str:
    env = SandboxedEnvironment(undefined=PreservingUndefined)
    return env.from_string(source).render(**context)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('{{ "{:.2f}".format(amount) }}', "{{ amount }}"),
        ('{{ "{:,}".format(total) }}', "{{ total }}"),
        ('{{ "{:%Y-%m-%d}".format(start_date) }}', "{{ start_date }}"),
        ('{{ "{:>6}".format(name) }}', "{{ name }}"),
        ('{{ "{:.2f}".format(popup.price) }}', "{{ popup.price }}"),
        ('{{ "{}".format(name) }}', "{{ name }}"),
    ],
)
def test_format_spec_on_undefined_keeps_the_placeholder(
    source: str, expected: str
) -> None:
    assert _render(source) == expected


def test_format_spec_on_defined_value_still_formats() -> None:
    assert _render('{{ "{:.2f}".format(amount) }}', amount=3.14159) == "3.14"


def test_render_preview_template_with_format_spec_on_undefined() -> None:
    html = get_email_service().render_preview_template(
        '<p>Total: {{ "{:.2f}".format(amount) }}</p>', {}
    )
    assert "{{ amount }}" in html
