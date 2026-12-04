"""Exercise the staging contact form's Freshdesk WAF limit.

The script uses Chromium to complete the contact form at the fixed staging URL.
Accepted submissions are forwarded to the production Freshdesk inbox, so the
support team may receive up to the requested number of real tickets. It never
accepts a URL argument and refuses to continue if navigation leaves the staging
host.

Requirements:
    - Python >=3.12.7,<3.13 and the project's test dependencies (including
      Playwright 1.54.0), or the matching Playwright Python Docker image below.
    - Chromium installed with ``poetry run playwright install chromium`` when
      running locally.
    - Network access to the staging site and an interactive terminal for the
      production-inbox confirmation prompt.

Local setup and run from the repository root:

    poetry install --with test
    poetry run playwright install chromium
    poetry run python scripts/staging_contact_waf_qa.py \\
        --count 15 --prefix "GC Notify WAF QA"

The prefix is placed at the start of the message body because the form has no
separate title field. Show the browser while testing by adding ``--headed``.
``--count`` accepts 1 to 15 attempts and defaults to 15. For example, a
smaller run is:

    poetry run python scripts/staging_contact_waf_qa.py \\
        --count 11 --prefix "GC Notify WAF QA"

The script asks for the exact phrase
``CREATE UP TO <count> REAL FRESHDESK TICKETS`` before sending anything. It
submits sequentially, does not retry, and stops if the wall-clock minute
changes or a result is unexpected.

Alternatively, run from the repository root in the matching Playwright image:

    docker run --rm -it --ipc=host \\
        -v "$PWD:/workspace" -w /workspace \\
        mcr.microsoft.com/playwright/python:v1.54.0-noble \\
        python scripts/staging_contact_waf_qa.py \\
            --count 15 --prefix "GC Notify WAF QA"

The Docker container needs network access to staging. The ``-it`` flags are
required for the confirmation prompt; no host Python or browser installation
is needed for the Docker invocation.
"""

import argparse
import sys
from datetime import datetime
from urllib.parse import urlsplit

STAGING_CONTACT_URL = "https://staging.notification.cdssandbox.xyz/en/contact"
STAGING_HOST = "staging.notification.cdssandbox.xyz"
MAX_ATTEMPTS = 15
TICKETS_PER_MINUTE_LIMIT = 10
SYNTHETIC_NAME = "GC Notify WAF QA"
SYNTHETIC_EMAIL = "waf-qa@example.com"


def parse_count(value: str) -> int:
    try:
        count = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("count must be an integer") from error

    if not 1 <= count <= MAX_ATTEMPTS:
        raise argparse.ArgumentTypeError(f"count must be between 1 and {MAX_ATTEMPTS}")
    return count


def build_message(prefix: str, attempt: int, total: int, sent_at: datetime) -> str:
    timestamp = sent_at.strftime("%Y-%m-%d %H:%M:%S %Z (%z)")
    return f"{prefix}\n\nWAF QA test from GC Notify staging. Submission {attempt}/{total}. Generated at {timestamp}."


def timestamps_in_minute(minute: str, *timestamps: datetime) -> bool:
    return bool(timestamps) and all(timestamp.strftime("%Y-%m-%d %H:%M") == minute for timestamp in timestamps)


def _assert_staging_url(url: str) -> None:
    parsed_url = urlsplit(url)
    if parsed_url.scheme != "https" or parsed_url.hostname != STAGING_HOST:
        raise RuntimeError(f"Refusing to continue outside the staging host: {url}")


def _confirm_side_effects(count: int) -> None:
    if not sys.stdin.isatty():
        raise SystemExit("Run this command in an interactive terminal to confirm production inbox side effects.")

    confirmation = f"CREATE UP TO {count} REAL FRESHDESK TICKETS"
    print(f"This will submit up to {count} staging form requests to the production Freshdesk inbox.")
    print(f"If the WAF is not blocking, as many as {count} real tickets may be created.")
    if input(f'Type "{confirmation}" to continue: ') != confirmation:
        raise SystemExit("Confirmation did not match; no submissions were made.")


def _run_attempt(page, attempt: int, total: int, prefix: str):
    page_response = page.goto(STAGING_CONTACT_URL, wait_until="domcontentloaded")
    _assert_staging_url(page.url)
    if page_response is None or page_response.status >= 400:
        status = "no response" if page_response is None else str(page_response.status)
        raise RuntimeError(f"Could not load the staging contact form (HTTP {status}).")

    page.locator("#name").fill(SYNTHETIC_NAME)
    page.locator("#email_address").fill(SYNTHETIC_EMAIL)
    page.locator('input[name="support_type"][value="other"]').check()

    with page.expect_response(
        lambda response: response.request.method == "POST" and urlsplit(response.url).path == "/en/contact",
        timeout=15_000,
    ) as identity_response_info:
        page.get_by_role("button", name="Continue", exact=True).click()
    identity_response = identity_response_info.value
    _assert_staging_url(page.url)

    if identity_response.status in (403, 429):
        return "blocked at identity step", identity_response.status, None, None
    if identity_response.status >= 400:
        raise RuntimeError(f"Identity form failed with HTTP {identity_response.status}.")
    if urlsplit(page.url).path != "/en/contact/message":
        raise RuntimeError("The identity form did not advance to the message step.")

    generated_at = datetime.now().astimezone()
    page.locator("#message").fill(build_message(prefix, attempt, total, generated_at))

    submission_started_at = datetime.now().astimezone()
    with page.expect_response(
        lambda response: response.request.method == "POST" and urlsplit(response.url).path == "/en/contact/message",
        timeout=15_000,
    ) as message_response_info:
        page.get_by_role("button", name="Send", exact=True).click()
    message_response = message_response_info.value
    response_received_at = datetime.now().astimezone()
    _assert_staging_url(page.url)

    if message_response.status in (403, 429):
        return "blocked", message_response.status, submission_started_at, response_received_at
    if message_response.status >= 400:
        raise RuntimeError(f"Message submission failed with HTTP {message_response.status}.")
    if page.get_by_role("heading", name="Thank you for contacting us", exact=True).count() != 1:
        return "unrecognized", message_response.status, submission_started_at, response_received_at
    return "accepted", message_response.status, submission_started_at, response_received_at


def run_test(count: int, prefix: str, headed: bool) -> int:
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise SystemExit("Install project test dependencies, then run `poetry run playwright install chromium`.") from error

    _confirm_side_effects(count)

    attempts = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=not headed)
            try:
                page = browser.new_page()
                page.set_default_timeout(10_000)
                page.set_default_navigation_timeout(15_000)

                first_minute = None
                same_minute = True
                for attempt in range(1, count + 1):
                    if first_minute and datetime.now().astimezone().strftime("%Y-%m-%d %H:%M") != first_minute:
                        print("Stopped: the wall-clock minute changed; the threshold test is inconclusive.")
                        break
                    try:
                        outcome, status, submission_started_at, response_received_at = _run_attempt(page, attempt, count, prefix)
                    except PlaywrightError as error:
                        print(f"Stopped at attempt {attempt}: browser interaction failed: {error}")
                        break

                    timestamp = (
                        submission_started_at.strftime("%Y-%m-%d %H:%M:%S %Z (%z)") if submission_started_at else "not submitted"
                    )
                    print(f"Attempt {attempt}/{count}: {outcome}, HTTP {status}, {timestamp}")
                    if outcome == "blocked at identity step":
                        print("Stopped: the identity POST was blocked; no ticket submission was tested.")
                        break
                    if outcome not in {"accepted", "blocked"}:
                        print("Stopped: the submission outcome was not recognized.")
                        break

                    attempts.append(outcome)
                    if submission_started_at and response_received_at:
                        minute = submission_started_at.strftime("%Y-%m-%d %H:%M")
                        if first_minute is None:
                            first_minute = minute
                        if not timestamps_in_minute(first_minute, submission_started_at, response_received_at):
                            same_minute = False
                            print("Stopped: the wall-clock minute changed; the threshold test is inconclusive.")
                            break
            finally:
                browser.close()
    except PlaywrightError as error:
        raise SystemExit(f"Could not run Chromium: {error}") from error

    accepted = attempts.count("accepted")
    blocked = attempts.count("blocked")
    expected_accepted = min(count, TICKETS_PER_MINUTE_LIMIT)
    expected_blocked = max(0, count - TICKETS_PER_MINUTE_LIMIT)
    print(f"Summary: {accepted} accepted, {blocked} blocked, {len(attempts)}/{count} attempts completed.")

    if len(attempts) == count and accepted == expected_accepted and blocked == expected_blocked and same_minute:
        print("PASS: the staging form accepted no more than 10 tickets in the tested minute.")
        return 0

    print("INCONCLUSIVE/FAIL: results did not match the expected 10-accepted, then-blocked threshold.")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Exercise the staging contact form's 10-tickets-per-minute WAF limit via Chromium."
    )
    parser.add_argument(
        "--count", type=parse_count, default=MAX_ATTEMPTS, help=f"submission attempts (1-{MAX_ATTEMPTS}; default: {MAX_ATTEMPTS})"
    )
    parser.add_argument("--prefix", required=True, help="prefix to include at the start of each test message")
    parser.add_argument("--headed", action="store_true", help="show the Chromium browser while the test runs")
    args = parser.parse_args()

    if not args.prefix.strip():
        parser.error("--prefix must not be empty")
    if len(args.prefix) > 500:
        parser.error("--prefix must be 500 characters or fewer")

    return run_test(args.count, args.prefix.strip(), args.headed)


if __name__ == "__main__":
    raise SystemExit(main())
