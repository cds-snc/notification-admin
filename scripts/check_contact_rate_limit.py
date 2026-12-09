import argparse
import sys
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

DEFAULT_BASE_URL = "https://dev.notification.cdssandbox.xyz"
MESSAGE = "Automated contact rate-limit test. No action required."
RATE_LIMIT_ERROR = "You have sent too many messages. Please wait a few minutes before trying again."
TIMEOUT_SECONDS = 15


def expect_status(response: requests.Response, expected: int) -> None:
    if response.status_code != expected:
        raise RuntimeError(
            f"{response.request.method} {response.url}: expected HTTP {expected}, got {response.status_code}. "
            "Check the configured limit, existing IP quota, and WAF rules."
        )


def csrf_token(response: requests.Response) -> str:
    expect_status(response, 200)
    field = BeautifulSoup(response.text, "html.parser").select_one('form input[name="csrf_token"]')
    value = field.get("value") if field else None
    if not isinstance(value, str) or not value:
        raise RuntimeError(f"No contact-form CSRF token at {response.url}; check for an authentication or WAF page.")
    return value


def prepare_message(session: requests.Session, base_url: str, email: str) -> str:
    contact_url = f"{base_url}/en/contact"
    message_url = f"{contact_url}/message"
    response = session.get(contact_url, timeout=TIMEOUT_SECONDS, allow_redirects=False)
    response = session.post(
        contact_url,
        data={
            "csrf_token": csrf_token(response),
            "name": "Rate limit test",
            "email_address": email,
            "support_type": "other",
        },
        headers={"Referer": contact_url},
        timeout=TIMEOUT_SECONDS,
        allow_redirects=False,
    )
    expect_status(response, 302)
    if urljoin(contact_url, response.headers.get("Location", "")) != message_url:
        raise RuntimeError("The first contact step did not redirect to the message form.")
    return csrf_token(session.get(message_url, timeout=TIMEOUT_SECONDS, allow_redirects=False))


def submit_message(session: requests.Session, base_url: str, email: str) -> requests.Response:
    token = prepare_message(session, base_url, email)
    message_url = f"{base_url}/en/contact/message"
    return session.post(
        message_url,
        data={"csrf_token": token, "message": MESSAGE},
        headers={"Referer": message_url},
        timeout=TIMEOUT_SECONDS,
        allow_redirects=False,
    )


def expect_success(response: requests.Response) -> None:
    expect_status(response, 200)
    heading = BeautifulSoup(response.text, "html.parser").find("h1")
    if heading is None or heading.get_text(strip=True) != "Thank you for contacting us":
        raise RuntimeError("HTTP 200 did not contain the contact thank-you page; the submission may have failed validation.")


def check_rate_limit(
    session: requests.Session, base_url: str, email: str, count: int, window_seconds: int, check_reset: bool
) -> None:
    started = time.monotonic()
    for attempt in range(1, count + 2):
        response = submit_message(session, base_url, email)
        print(f"Submission {attempt}/{count + 1}: HTTP {response.status_code}")
        if time.monotonic() - started >= window_seconds:
            raise RuntimeError("The test exceeded the rate-limit window; the burst result is inconclusive.")
        if attempt <= count:
            expect_success(response)
        else:
            expect_status(response, 429)
            page = BeautifulSoup(response.text, "html.parser")
            error = page.select_one("#message-error-message")
            if error is None or RATE_LIMIT_ERROR not in error.get_text():
                raise RuntimeError("HTTP 429 did not contain the contact-form error; it may be a WAF response.")
            message = page.select_one('textarea[name="message"]')
            if message is None or message.get_text().strip() != MESSAGE:
                raise RuntimeError("The rate-limited form did not preserve the entered message.")

    prepare_message(session, base_url, email)
    print("PASS: the application blocked submission N+1, preserved the message, and left GET/first-step routes available.")
    if check_reset:
        print(f"Waiting {window_seconds + 1} seconds to verify the window resets...", flush=True)
        time.sleep(window_seconds + 1)
        expect_success(submit_message(session, base_url, email))
        print("PASS: a new submission succeeded after the window expired.")


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Test the anonymous contact-form IP rate limit using real cookies and CSRF.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"Target app URL (default: {DEFAULT_BASE_URL})")
    parser.add_argument("--count", type=positive_int, required=True, help="Deployed CONTACT_RATE_LIMIT_COUNT value")
    parser.add_argument("--window-seconds", type=positive_int, default=300, help="Deployed CONTACT_RATE_LIMIT_WINDOW_SECONDS")
    parser.add_argument("--email", required=True, help="A test email address you control")
    parser.add_argument(
        "--check-reset", action="store_true", help="Also wait a full window and verify another submission succeeds"
    )
    parser.add_argument(
        "--confirm-test-mode",
        action="store_true",
        required=True,
        help="Confirm TEST_RATE_LIMIT=true is deployed. The script cannot verify this and otherwise creates real tickets.",
    )
    args = parser.parse_args(argv)
    print("Ensure Redis is enabled and this IP has no submissions in the current window.", flush=True)
    try:
        with requests.Session() as session:
            check_rate_limit(session, args.base_url.rstrip("/"), args.email, args.count, args.window_seconds, args.check_reset)
    except (requests.RequestException, RuntimeError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
