from urllib.parse import parse_qs

import pytest
from scripts.check_contact_rate_limit import DEFAULT_BASE_URL, MESSAGE, RATE_LIMIT_ERROR, main

CONTACT_URL = f"{DEFAULT_BASE_URL}/en/contact"
MESSAGE_URL = f"{CONTACT_URL}/message"
FORM = '<form><input name="csrf_token" value="test-csrf-token"></form>'
SUCCESS = "<h1>Thank you for contacting us</h1>"
BLOCKED = f'<span id="message-error-message">{RATE_LIMIT_ERROR}</span><textarea name="message">\r\n{MESSAGE}</textarea>'
ARGS = ["--count", "3", "--email", "rate-limit@example.com", "--confirm-test-mode"]


@pytest.fixture
def contact_endpoints(requests_mock):
    requests_mock.get(CONTACT_URL, text=FORM)
    requests_mock.post(CONTACT_URL, status_code=302, headers={"Location": "/en/contact/message"})
    requests_mock.get(MESSAGE_URL, text=FORM)
    requests_mock.post(
        MESSAGE_URL,
        [{"text": SUCCESS}] * 3 + [{"status_code": 429, "text": BLOCKED}, {"text": SUCCESS}],
    )
    return requests_mock


@pytest.mark.parametrize("check_reset", [False, True])
def test_script_checks_contact_burst_and_optional_reset(contact_endpoints, mocker, check_reset, capsys):
    sleep = mocker.patch("scripts.check_contact_rate_limit.time.sleep")
    assert main(ARGS + (["--check-reset"] if check_reset else [])) == 0

    submissions = [
        request for request in contact_endpoints.request_history if request.method == "POST" and request.url == MESSAGE_URL
    ]
    assert len(submissions) == (5 if check_reset else 4)
    for request in submissions:
        assert parse_qs(request.text) == {"csrf_token": ["test-csrf-token"], "message": [MESSAGE]}
        assert request.headers["Referer"] == MESSAGE_URL
    identity_posts = [
        request for request in contact_endpoints.request_history if request.method == "POST" and request.url == CONTACT_URL
    ]
    assert len(identity_posts) == len(submissions) + 1
    if check_reset:
        sleep.assert_called_once_with(301)
    else:
        sleep.assert_not_called()
    assert "PASS:" in capsys.readouterr().out


@pytest.mark.parametrize(
    "status, body, expected_error",
    [
        (429, "<h1>Too many requests</h1>", "may be a WAF response"),
        (403, "<h1>Forbidden</h1>", "expected HTTP 429, got 403"),
        (200, SUCCESS, "expected HTTP 429, got 200"),
        (429, f'<span id="message-error-message">{RATE_LIMIT_ERROR}</span>', "did not preserve the entered message"),
    ],
)
def test_script_rejects_non_application_blocks_or_missing_message(contact_endpoints, status, body, expected_error, capsys):
    contact_endpoints.post(MESSAGE_URL, [{"text": SUCCESS}] * 3 + [{"status_code": status, "text": body}])
    assert main(ARGS) == 1
    assert expected_error in capsys.readouterr().err


def test_script_does_not_submit_when_csrf_token_is_missing(contact_endpoints, capsys):
    contact_endpoints.get(CONTACT_URL, text="<h1>Sign in</h1>")
    assert main(ARGS) == 1
    assert "No contact-form CSRF token" in capsys.readouterr().err
    assert not any(request.method == "POST" for request in contact_endpoints.request_history)


def test_script_requires_mock_mode_confirmation_before_making_requests(requests_mock):
    with pytest.raises(SystemExit) as error:
        main(["--count", "3", "--email", "rate-limit@example.com"])
    assert error.value.code == 2
    assert not requests_mock.called
