"""`POST /email-templates/preview` with a format spec on a variable that has no value.

Regression: ``"{:.2f}".format(amount)`` with ``amount`` missing raised
``TypeError`` from ``PreservingUndefined.__format__``. In the subject that
escaped as a 500. The preview should keep the ``{{ amount }}`` placeholder.
"""


def test_preview_keeps_placeholder_for_format_spec_on_undefined(
    client, admin_token_tenant_a: str
) -> None:
    response = client.post(
        "/api/v1/email-templates/preview",
        headers={"Authorization": f"Bearer {admin_token_tenant_a}"},
        json={
            "template_type": "login_code_human",
            "subject": 'Total {{ "{:.2f}".format(amount) }}',
            "html_content": '<p>Total: {{ "{:,.2f}".format(amount) }}</p>',
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["rendered_subject"] == "Total {{ amount }}"
    assert "{{ amount }}" in body["rendered_html"]


def test_preview_with_a_broken_subject_is_a_400(
    client, admin_token_tenant_a: str
) -> None:
    response = client.post(
        "/api/v1/email-templates/preview",
        headers={"Authorization": f"Bearer {admin_token_tenant_a}"},
        json={
            "template_type": "login_code_human",
            "subject": "Hello {{ name ",
            "html_content": "<p>Hi</p>",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"].startswith("Subject rendering error")
