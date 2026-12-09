import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Thread

import pytest
from flask import current_app, url_for
from flask_login import current_user
from redis import Redis
from redis.exceptions import ConnectionError, TimeoutError
from scripts.check_contact_rate_limit import main as check_contact_rate_limit
from werkzeug.serving import make_server

from app import user_api_client
from app.main.views import contact
from tests.conftest import normalize_spaces


def assert_no_back_link(page):
    assert len(page.select(".back-link")) == 0


def assert_has_back_link(page):
    assert len(page.select(".back-link")) == 1


def test_contact_page_does_not_require_login(client_request):
    client_request.logout()
    client_request.get(".contact", _expected_status=302)


def test_identity_step_logged_in(client_request, mocker):
    mock_send_contact_request = mocker.patch("app.user_api_client.send_contact_request")

    # No name or email address fields are present
    page = client_request.get(
        ".contact_lang",
        lang_code="en",
        _expected_status=200,
    )

    assert set(input["name"] for input in page.select("input")) == set(["support_type", "csrf_token"])

    # Select a contact reason and submit the form
    page = client_request.post(
        ".contact_lang", lang_code="en", _expected_status=200, _follow_redirects=True, _data={"support_type": "other"}
    )

    # On step 2, to type a message
    assert_has_back_link(page)
    assert page.select_one(".back-link")["href"] == url_for(".contact")
    assert normalize_spaces(page.find("h1").text) == "Tell us more"

    # Message step
    page = client_request.post("main.message_lang", lang_code="en", _expected_status=200, _data={"message": "My message"})

    # Contact email has been sent
    assert_no_back_link(page)
    assert normalize_spaces(page.find("h1").text) == "Thank you for contacting us"
    mock_send_contact_request.assert_called_once()


def test_identity_step_validates(client_request):
    client_request.logout()

    page = client_request.post(
        ".contact_lang",
        lang_code="en",
        _expected_status=200,
        _data={"name": "", "email_address": "foo", "support_type": ""},
    )

    assert [(error["data-error-label"], normalize_spaces(error.text)) for error in page.select(".error-message")] == [
        ("name", "Enter your name"),
        ("email_address", "Enter a valid email address"),
        ("support_type", "Error: You need to choose an option"),
    ]
    assert_no_back_link(page)


def test_back_link_goes_to_previous_step(client_request):
    client_request.logout()

    page = client_request.post(
        ".contact_lang",
        lang_code="en",
        _expected_status=200,
        _follow_redirects=True,
        _data={
            "name": "John",
            "email_address": "john@example.com",
            "support_type": "other",
        },
    )

    assert page.select_one(".back-link")["href"] == url_for(".contact")

    page = client_request.get_url(page.select_one(".back-link")["href"], _test_page_title=False, _follow_redirects=True)

    # Fields have been saved and are filled
    assert page.select_one("input[checked]")["value"] == "other"
    assert [(input["name"], input["value"]) for input in page.select("input") if input["name"] in ["name", "email_address"]] == [
        ("name", "John"),
        ("email_address", "john@example.com"),
    ]


@pytest.mark.parametrize("support_type", ["ask_question", "technical_support", "give_feedback", "other"])
def test_message_step_validates(client_request, support_type, mocker):
    mock_send_contact_request = mocker.patch("app.user_api_client.send_contact_request")

    page = client_request.post(
        ".contact_lang",
        lang_code="en",
        _expected_status=200,
        _follow_redirects=True,
        _data={
            "name": "John",
            "email_address": "john@example.com",
            "support_type": support_type,
        },
    )

    page = client_request.post(
        ".message_lang", lang_code="en", _expected_status=200, _follow_redirects=True, _data={"message": ""}
    )

    assert_has_back_link(page)

    assert [(error["data-error-label"], normalize_spaces(error.text)) for error in page.select(".error-message")] == [
        ("message", "You need to enter something if you want to contact us")
    ]

    mock_send_contact_request.assert_not_called()


@pytest.mark.parametrize("support_type", ["not_a_choice", "a11y_feedback", "newsletter_signup", ""])
def test_message_step_redirects_to_identity_step_for_unsupported_support_type(client_request, support_type, mocker):
    mock_send_contact_request = mocker.patch("app.user_api_client.send_contact_request")

    client_request.post(
        ".contact_lang",
        lang_code="en",
        _expected_status=200,
        _follow_redirects=True,
        _data={
            "name": "John",
            "email_address": "john@example.com",
            "support_type": "other",
        },
    )

    client_request.post(
        ".message_lang",
        lang_code="en",
        _data={"message": "hello", "support_type": support_type},
        _expected_redirect=url_for("main.contact_lang", lang_code="en"),
    )

    mock_send_contact_request.assert_not_called()


def test_saves_form_to_session(client_request, mocker):
    mock_send_contact_request = mocker.patch("app.user_api_client.send_contact_request")

    data = {
        "name": "John",
        "email_address": "john@example.com",
        "support_type": "other",
    }

    client_request.logout()

    with client_request.session_transaction() as session:
        session["contact_form"] = data

    client_request.post(
        ".contact_lang",
        lang_code="en",
        _expected_status=200,
        _follow_redirects=True,
        _data=data,
    )

    # Leaving form
    client_request.get(".sign_in")

    # Going back
    page = client_request.get(".contact_lang", lang_code="en", _test_page_title=False)

    # Fields have been saved and are filled
    assert page.select_one("input[checked]")["value"] == "other"
    assert [(input["name"], input["value"]) for input in page.select("input") if input["name"] in ["name", "email_address"]] == [
        ("name", "John"),
        ("email_address", "john@example.com"),
    ]

    # Validating first step
    client_request.post(
        ".contact_lang",
        lang_code="en",
        _expected_status=200,
        _follow_redirects=True,
        _data={
            "name": "John",
            "email_address": "john@example.com",
            "support_type": "other",
        },
    )

    # Leaving form
    client_request.get(".sign_in")

    # Going back
    page = client_request.get(".message_lang", lang_code="en", _test_page_title=False)
    assert normalize_spaces(page.find("h1").text) == "Tell us more"

    # Filling a message
    data.update({"message": "My message"})
    page = client_request.post(".message_lang", lang_code="en", _expected_status=200, _follow_redirects=True, _data=data)

    assert_no_back_link(page)
    assert normalize_spaces(page.find("h1").text) == "Thank you for contacting us"

    mock_send_contact_request.assert_called_once()

    # Going back
    page = client_request.get(".contact_lang", lang_code="en", _test_page_title=False)

    # Fields are blank
    assert page.select_one("input[checked]") is None
    assert [(input["name"], input["value"]) for input in page.select("input") if input["name"] in ["name", "email_address"]] == [
        ("name", ""),
        ("email_address", ""),
    ]


@pytest.mark.parametrize(
    "support_type, expected_heading, friendly_support_type",
    [
        ("ask_question", "Ask a question", "Ask a question"),
        ("technical_support", "Get technical support", "Get technical support"),
        ("give_feedback", "Give feedback", "Give feedback"),
        ("other", "Tell us more", "Other"),
    ],
)
def test_all_reasons_message_step_success(
    client_request,
    mocker,
    support_type,
    expected_heading,
    friendly_support_type,
):
    mock_send_contact_request = mocker.patch("app.user_api_client.send_contact_request")

    page = client_request.post(
        ".contact_lang",
        lang_code="en",
        _expected_status=200,
        _follow_redirects=True,
        _data={
            "name": "John",
            "support_type": support_type,
            "email_address": "john@example.com",
        },
    )

    assert_has_back_link(page)
    assert normalize_spaces(page.find("h1").text) == expected_heading

    message = "This is my message"
    page = client_request.post(".message_lang", lang_code="en", _expected_status=200, _data={"message": message})

    assert_no_back_link(page)
    assert normalize_spaces(page.find("h1").text) == "Thank you for contacting us"

    profile = url_for(".user_information", user_id=current_user.id, _external=True)

    mock_send_contact_request.assert_called_once_with(
        {
            "message": message,
            "name": "John",
            "support_type": support_type,
            "email_address": "john@example.com",
            "user_profile": profile,
            "friendly_support_type": friendly_support_type,
        }
    )


def test_contact_lang_url_switches_session_language(client_request):
    # Set session language to 'fr', visit /en/contact, should update session to 'en' and reload
    with client_request.session_transaction() as session:
        session["userlang"] = "fr"

    client_request.get(
        ".contact_lang",
        lang_code="en",
        _expected_status=200,
        _follow_redirects=True,
    )
    # After redirect, session should be 'en'
    with client_request.session_transaction() as session:
        assert session["userlang"] == "en"

    # Now set session language to 'en', visit /fr/contact, should update session to 'fr' and reload
    with client_request.session_transaction() as session:
        session["userlang"] = "en"
    client_request.get(
        ".contact_lang",
        lang_code="fr",
        _expected_status=200,
        _follow_redirects=True,
    )
    with client_request.session_transaction() as session:
        assert session["userlang"] == "fr"


@pytest.mark.parametrize("lang_code, config_key", [("en", "A11Y_FEEDBACK_URL_EN"), ("fr", "A11Y_FEEDBACK_URL_FR")])
def test_a11y_feedback_redirects_to_external_form(client_request, lang_code, config_key):
    """Test that selecting a11y_feedback redirects to the appropriate language feedback form"""
    client_request.logout()

    # Set session language to match the lang_code to avoid language sync redirect
    with client_request.session_transaction() as session:
        session["userlang"] = lang_code

    expected_url = current_app.config[config_key]

    client_request.post(
        ".contact_lang",
        lang_code=lang_code,
        _expected_status=302,
        _expected_redirect=expected_url,
        _data={
            "name": "John",
            "email_address": "john@example.com",
            "support_type": "a11y_feedback",
        },
    )


def test_newsletter_signup_redirects_to_subscription_page(client_request):
    """Test that selecting newsletter_signup redirects to the newsletter subscription page with email pre-populated"""
    client_request.logout()

    # Set session language to avoid language sync redirect
    with client_request.session_transaction() as session:
        session["userlang"] = "en"

    client_request.post(
        ".contact_lang",
        lang_code="en",
        _expected_status=302,
        _expected_redirect=url_for("main.newsletter_subscription", email="john@example.com"),
        _data={
            "name": "John",
            "email_address": "john@example.com",
            "support_type": "newsletter_signup",
        },
    )


@pytest.fixture
def contact_rate_limit_redis(app_, mocker):
    executable = shutil.which("redis-server")
    if not executable:
        pytest.skip("Contact rate-limit integration tests require redis-server")

    # Use an isolated socket and disable persistence; never touch a developer's Redis.
    with tempfile.TemporaryDirectory(prefix="contact-redis-", dir="/tmp") as directory:
        socket = f"{directory}/redis.sock"
        process = subprocess.Popen(
            [executable, "--port", "0", "--unixsocket", socket, "--save", "", "--appendonly", "no"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )
        store = Redis(unix_socket_path=socket)
        try:
            deadline = time.monotonic() + 5
            while True:
                try:
                    store.ping()
                    break
                except ConnectionError:
                    if process.poll() is not None or time.monotonic() >= deadline:
                        pytest.fail("Isolated contact-test Redis did not start")
                    time.sleep(0.01)
            client = mocker.patch("app.contact_rate_limit.redis_client")
            client.active = True
            client.redis_store = store
            app_.config.update(CONTACT_RATE_LIMIT_COUNT=3, CONTACT_RATE_LIMIT_WINDOW_SECONDS=300)
            yield store
        finally:
            store.connection_pool.disconnect()
            process.terminate()
            process.wait(timeout=5)


@pytest.fixture
def submit_contact(client_request, mocker):
    mocker.patch("app.user_api_client.send_contact_request")

    def submit(ip="192.0.2.1", message="My message", lang="en"):
        with client_request.session_transaction() as session:
            session["userlang"] = lang
            session["contact_form"] = {
                "name": "John",
                "email_address": "john@example.com",
                "support_type": "other",
            }
        return client_request.logged_in_client.post(
            url_for("main.message_lang", lang_code=lang),
            data={"message": message},
            headers={"X-Forwarded-For": f"{ip}, 192.0.2.254"},
        )

    return submit


@pytest.mark.integration
@pytest.mark.usefixtures("contact_rate_limit_redis")
class TestContactRateLimit:
    def test_remote_script_against_app_with_csrf(self, app_, mocker):
        app_.config.update(TEST_RATE_LIMIT=True, WTF_CSRF_ENABLED=True)
        send = mocker.patch("app.user_api_client.send_contact_request")
        with make_server("127.0.0.1", 0, app_) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                assert (
                    check_contact_rate_limit(
                        [
                            "--base-url",
                            f"http://127.0.0.1:{server.server_port}",
                            "--count",
                            "3",
                            "--email",
                            "rate-limit@example.com",
                            "--confirm-test-mode",
                        ]
                    )
                    == 0
                )
            finally:
                server.shutdown()
                thread.join(timeout=5)
        send.assert_not_called()

    @pytest.mark.parametrize("test_rate_limit", [True, False])
    def test_simulated_submissions_still_consume_limit(self, app_, client_request, submit_contact, test_rate_limit):
        app_.config["TEST_RATE_LIMIT"] = test_rate_limit
        for _ in range(3):
            response = submit_contact()
            assert response.status_code == 200
            assert "Thank you for contacting us" in response.get_data(as_text=True)
            with client_request.session_transaction() as session:
                assert "contact_form" not in session

        assert submit_contact(message="Keep this message").status_code == 429
        assert user_api_client.send_contact_request.call_count == (0 if test_rate_limit else 3)

    @pytest.mark.parametrize("count", [1, 3])
    @pytest.mark.parametrize(
        "lang, error",
        [
            ("en", "You have sent too many messages. Please wait a few minutes before trying again."),
            ("fr", "Vous avez envoyé trop de messages. Veuillez patienter quelques minutes avant de réessayer."),
        ],
    )
    def test_blocks_only_after_configured_count(self, app_, submit_contact, mocker, count, lang, error):
        app_.config["CONTACT_RATE_LIMIT_COUNT"] = count
        send = mocker.spy(contact, "send_contact_request")
        warning = mocker.patch.object(app_.logger, "warning")
        for _ in range(count):
            assert submit_contact(lang=lang).status_code == 200

        user_id = current_user.id
        response = submit_contact(lang=lang, message="Keep my entered message")

        assert response.status_code == 429
        assert error in response.get_data(as_text=True)
        assert "Keep my entered message" in response.get_data(as_text=True)
        assert send.call_count == count
        assert user_api_client.send_contact_request.call_count == count
        warning.assert_called_once_with("Contact rate limit exceeded: ip=%s user_id=%s", "192.0.2.1", user_id)

    def test_window_resets_and_blocked_requests_do_not_extend_it(self, app_, submit_contact):
        app_.config.update(CONTACT_RATE_LIMIT_COUNT=1, CONTACT_RATE_LIMIT_WINDOW_SECONDS=1)
        assert submit_contact().status_code == 200
        time.sleep(0.6)
        assert submit_contact().status_code == 429
        time.sleep(0.5)
        assert submit_contact().status_code == 200

    def test_different_ips_have_independent_limits(self, client_request, submit_contact):
        client_request.logout()
        for _ in range(3):
            assert submit_contact(ip="192.0.2.1").status_code == 200
        assert submit_contact(ip="192.0.2.1").status_code == 429
        assert submit_contact(ip="192.0.2.2").status_code == 200

    def test_user_limit_applies_across_ips_without_consuming_new_ip_limit(
        self, client_request, submit_contact, contact_rate_limit_redis
    ):
        for index in range(3):
            assert submit_contact(ip=f"192.0.2.{index + 1}").status_code == 200
        assert submit_contact(ip="192.0.2.4").status_code == 429
        assert contact_rate_limit_redis.zcard("contact-rate-limit:ip:192.0.2.4") == 0

        client_request.logout()
        assert submit_contact(ip="192.0.2.4").status_code == 200

    def test_concurrent_burst_reserves_only_three_submissions(self, app_, contact_rate_limit_redis):
        def reserve(_):
            with app_.app_context():
                return contact.contact_rate_limit_exceeded("192.0.2.1", "test-user")

        with ThreadPoolExecutor(max_workers=15) as executor:
            results = list(executor.map(reserve, range(15)))

        assert results.count(False) == 3
        assert results.count(True) == 12
        assert contact_rate_limit_redis.zcard("contact-rate-limit:ip:192.0.2.1") == 3
        assert contact_rate_limit_redis.zcard("contact-rate-limit:user:test-user") == 3

    def test_direct_post_without_first_step_still_returns_429(self, client_request, mocker):
        mocker.patch("app.user_api_client.send_contact_request")
        for expected_status in [200, 200, 200, 429]:
            response = client_request.logged_in_client.post(
                url_for("main.message_lang", lang_code="en"),
                data={"name": "John", "email_address": "john@example.com", "support_type": "other", "message": "My message"},
                headers={"X-Forwarded-For": "192.0.2.1"},
            )
            assert response.status_code == expected_status
        assert user_api_client.send_contact_request.call_count == 3

    def test_api_failures_still_consume_submissions(self, submit_contact):
        user_api_client.send_contact_request.side_effect = contact.HTTPError(message="API unavailable")
        for _ in range(3):
            assert submit_contact().status_code == 200
        assert submit_contact().status_code == 429
        assert user_api_client.send_contact_request.call_count == 3

    def test_get_first_step_and_invalid_forms_do_not_consume_limit(self, client_request, submit_contact, mocker):
        from app.contact_rate_limit import redis_client

        evaluate = mocker.spy(redis_client.redis_store, "eval")
        for _ in range(4):
            client_request.get(".contact_lang", lang_code="en", _test_page_title=False)
            client_request.post(
                ".contact_lang",
                lang_code="en",
                _data={"name": "John", "email_address": "john@example.com", "support_type": "other"},
            )
            client_request.get(".message_lang", lang_code="en", _test_page_title=False)
            assert submit_contact(message="").status_code == 200

        evaluate.assert_not_called()
        assert submit_contact().status_code == 200

        for _ in range(2):
            assert submit_contact().status_code == 200
        # Even with an exhausted limit, GET and first-step POST remain available.
        client_request.post(".contact_lang", lang_code="en", _data={"support_type": "other"})
        client_request.get(".message_lang", lang_code="en", _test_page_title=False)
        assert submit_contact().status_code == 429

    @pytest.mark.parametrize("error", [ConnectionError, TimeoutError])
    def test_redis_failure_fails_open(self, app_, submit_contact, contact_rate_limit_redis, mocker, error):
        mocker.patch.object(contact_rate_limit_redis, "eval", side_effect=error("Redis unavailable"))
        warning = mocker.patch.object(app_.logger, "warning")

        assert submit_contact().status_code == 200
        user_api_client.send_contact_request.assert_called_once()
        warning.assert_called_once_with("Contact rate limit unavailable: Redis failed", exc_info=True)

    def test_disabled_redis_fails_open(self, app_, submit_contact, mocker):
        mocker.patch("app.contact_rate_limit.redis_client.active", False)
        warning = mocker.patch.object(app_.logger, "warning")
        assert submit_contact().status_code == 200
        warning.assert_called_once_with("Contact rate limit unavailable: Redis is disabled")
