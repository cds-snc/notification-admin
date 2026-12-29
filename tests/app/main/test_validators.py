from datetime import timedelta
from unittest.mock import Mock

import pytest
import requests
from app.main.forms import OptionalIntegerRange, RegisterUserForm, ServiceSmsSenderForm, ValidTeamMemberDomain
from app.main.validators import (
    NoCommasInPlaceHolders,
    OnlySMSCharacters,
    ValidGovEmail,
    _callback_policy_error_message,
    validate_callback_url,
)
from flask import g
from notifications_utils.safe_https import HTTPSPolicyError, ResolvedAddress, SafeHTTPSClient
from wtforms import ValidationError
from wtforms.validators import StopValidation

from tests.conftest import set_config


@pytest.mark.parametrize("password", ["notification", "11111111", "kittykat", "blackbox"])
def test_should_raise_validation_error_for_password(
    client,
    mock_get_user_by_email,
    password,
):
    form = RegisterUserForm()
    form.name.data = "test"
    form.email_address.data = "teset@example.gc.ca"
    form.mobile_number.data = "16502532222"
    form.password.data = password

    form.validate()

    assert (
        "Use a mix of at least 8 numbers, special characters, upper and lower case letters. Separate any words with a space."
        in form.errors["password"][0]
    )


def test_valid_email_not_in_valid_domains(
    client,
    mock_get_organisations,
):
    form = RegisterUserForm(email_address="test@test.com", mobile_number="16502532222")
    assert not form.validate()
    assert "not on our list of government domains" in form.errors["email_address"][0]


def test_valid_email_in_valid_domains(client):
    form = RegisterUserForm(
        name="test",
        email_address="test@my.gc.ca",
        mobile_number="6502532222",
        password="an uncommon password",
        tou_agreed="true",
    )
    form.validate()
    assert form.errors == {}


def test_invalid_email_address_error_message(
    client,
    mock_get_organisations,
):
    form = RegisterUserForm(
        name="test",
        email_address="test.com",
        mobile_number="6502532222",
        password="1234567890",
    )
    assert not form.validate()

    form = RegisterUserForm(
        name="test",
        email_address="test.com",
        mobile_number="6502532222",
        password="1234567890",
    )
    assert not form.validate()


def _gen_mock_field(x):
    return Mock(data=x)


@pytest.mark.parametrize(
    "email",
    [
        "test@canada.ca",
        "test@CANADA.CA",
        "test@cds-snc.CA",
        "test@test.test.gc.ca",
        "test@test.gc.ca",
    ],
)
def test_valid_list_of_white_list_email_domains(
    client,
    email,
):
    email_domain_validators = ValidGovEmail()
    email_domain_validators(None, _gen_mock_field(email))


@pytest.mark.parametrize(
    "email, raises",
    [
        ("test@team-domain.ca", False),
        ("test@cds-snc.ca", False),
        ("test@not-my-team.ca", True),
        ("test@any.domain.gc.ca", False),
        ("test@servicecanada.gc.ca", False),
        ("test@trickygc.ca", True),
    ],
)
def test_valid_team_only_email_domains(email, app_, raises):
    with app_.app_context(), app_.test_request_context():
        g.team_member_email_domains = set(["team-domain.ca", "cds-snc.ca", "gc.ca"])

        team_only_domain_validator = ValidTeamMemberDomain()

        if raises:
            with pytest.raises(ValidationError):
                team_only_domain_validator(None, _gen_mock_field(email))
        else:
            team_only_domain_validator(None, _gen_mock_field(email))


@pytest.mark.parametrize(
    "email",
    [
        "test@cacanada.ca",
        "test@gc.ca.ca",
        "test@gc.test.ca",
        "test@camod.ca",
        "test@canada.ca.ca",
        "test@canada.test.ca",
        "test@caddc-canada.org",
        "test@canada.org.ca",
        "test@canada.ca.org",
        "test@cacanada.scot",
    ],
)
def test_invalid_list_of_white_list_email_domains(
    client,
    email,
    mock_get_organisations,
):
    email_domain_validators = ValidGovEmail()
    with pytest.raises(ValidationError):
        email_domain_validators(None, _gen_mock_field(email))


@pytest.mark.parametrize(
    "email",
    [
        "test@parl.gc.ca",
        "test@notify.parl.gc.ca",
    ],
)
def test_blocked_signup_email_domains_are_rejected(client, app_, email):
    with app_.app_context():
        app_.config["BLOCKED_SIGNUP_EMAIL_DOMAINS"] = ["parl.gc.ca"]

        email_domain_validator = ValidGovEmail()
        with pytest.raises(ValidationError) as error:
            email_domain_validator(None, _gen_mock_field(email))

        assert "not on our list of government domains" in str(error.value)


def test_for_commas_in_placeholders(client):
    with pytest.raises(ValidationError) as error:
        NoCommasInPlaceHolders()(None, _gen_mock_field("Hello ((name,date))"))
    assert str(error.value) == "You cannot put commas between double brackets"
    NoCommasInPlaceHolders()(None, _gen_mock_field("Hello ((name))"))


@pytest.mark.parametrize("msg", ["The quick brown fox", "Thé “quick” bröwn fox\u200b"])
def test_sms_character_validation(client, msg):
    OnlySMSCharacters()(None, _gen_mock_field(msg))


@pytest.mark.parametrize(
    "data, err_msg",
    [
        (
            "∆ abc 📲 def 📵 ghi",
            ("You can’t use ∆, 📲 or 📵 in text messages. They won’t show up properly on everyone’s phones."),
        ),
        (
            "📵",
            ("You can’t use 📵 in text messages. It won’t show up properly on everyone’s phones."),
        ),
    ],
)
def test_non_sms_character_validation(data, err_msg, client):
    with pytest.raises(ValidationError) as error:
        OnlySMSCharacters()(None, _gen_mock_field(data))

    assert str(error.value) == err_msg


def test_sms_sender_form_validation(
    client,
    mock_get_user_by_email,
):
    form = ServiceSmsSenderForm()

    form.sms_sender.data = "elevenchars"
    form.validate()
    assert not form.errors

    form.sms_sender.data = ""
    form.validate()
    assert "This cannot be empty" == form.errors["sms_sender"][0]

    form.sms_sender.data = "morethanelevenchars"
    form.validate()
    assert "Enter 11 characters or fewer" == form.errors["sms_sender"][0]

    form.sms_sender.data = "###########"
    form.validate()
    assert "Use letters and numbers only" == form.errors["sms_sender"][0]

    form.sms_sender.data = "333"
    form.validate()
    assert "Enter 4 characters or more" == form.errors["sms_sender"][0]

    form.sms_sender.data = "4444"
    form.validate()
    assert not form.errors

    form.sms_sender.data = "00111222333"
    form.validate()
    assert "Can't start with 00" == form.errors["sms_sender"][0]


@pytest.mark.parametrize(
    "trigger_data, field_data, expected_error",
    [
        # Case 1: Trigger not activated
        ("option_a", "invalid", "StopValidation"),
        ("option_a", None, "StopValidation"),
        ("option_a", "", "StopValidation"),
        # Case 2: Trigger activated, valid values
        ("trigger_value", 1000, "StopValidation"),
        ("trigger_value", 5000, "StopValidation"),
        # Case 3: Trigger actived, empty values
        ("trigger_value", None, "This cannot be empty"),
        ("trigger_value", "", "This cannot be empty"),
        # Case 4: Trigger actived, values not within min and max
        ("trigger_value", 999, "Number must be more than 1,000"),
        ("trigger_value", 5001, "Number must be less than 5,000"),
    ],
)
def test_optional_integer_range_validation(trigger_data, field_data, expected_error, mocker):
    # Mock locale
    mocker.patch("app.get_current_locale", return_value="en")

    # Form mock with trigger field
    form = Mock()
    form.trigger_field = Mock(data=trigger_data)

    # Integer field mock
    field = Mock(data=field_data)
    field.errors = []

    # Init validator
    validator = OptionalIntegerRange(
        trigger_field="trigger_field",
        trigger_value="trigger_value",
        min=1000,
        max=5000,
    )

    if expected_error:
        # Test when we expect an error
        if expected_error == "StopValidation":
            with pytest.raises(StopValidation):
                validator(form, field)
        else:
            with pytest.raises(ValidationError) as error:
                validator(form, field)
            assert str(error.value) == expected_error
    else:
        # Test when we expect no error
        validator(form, field)
        assert field.errors == []


def test_optional_integer_range_custom_message():
    form = Mock()
    form.trigger_field = Mock(data="trigger_value")
    field = Mock(data=None)

    validator = OptionalIntegerRange(
        trigger_field="trigger_field",
        trigger_value="trigger_value",
        message="Custom error message",
    )

    with pytest.raises(ValidationError) as exc:
        validator(form, field)
    assert str(exc.value) == "Custom error message"


@pytest.mark.parametrize(
    "code, expected_message",
    [
        ("unsafe_address", "Enter a public URL. Callback URLs cannot point to private or internal addresses."),
        ("metadata_address", "Enter a public URL. Callback URLs cannot point to private or internal addresses."),
        ("invalid_url", "Enter a valid HTTPS callback URL."),
        ("invalid_host", "Enter a valid HTTPS callback URL."),
        ("unsupported_scheme", "Enter a valid HTTPS callback URL."),
        ("connection_failed", "This callback URL cannot be used. Check the URL and try again."),
    ],
)
def test_callback_policy_errors_have_user_facing_messages(code, expected_message):
    assert str(_callback_policy_error_message(code)) == expected_message


def test_callback_health_check_uses_safe_https_client(app_, mocker):
    safe_client = mocker.MagicMock()
    safe_client.__enter__.return_value = safe_client
    safe_client.post.return_value = Mock(status_code=200)
    mocker.patch("app.main.validators.SafeHTTPSClient", return_value=safe_client)
    mocker.patch("app.main.validators.time.monotonic", side_effect=[10, 10.3])
    legacy_post = mocker.patch("app.main.validators.requests.post")

    with app_.test_request_context():
        with set_config(app_, "FF_CALLBACK_SSRF_PROTECTION", True):  # TODO: REMOVE WHEN FF_CALLBACK_SSRF_PROTECTION IS REMOVED
            validate_callback_url("https://callback.example/hook", "secret-token")

    legacy_post.assert_not_called()
    safe_client.post.assert_called_once_with(
        "https://callback.example/hook",
        body='{"health_check": true}',
        headers={"Content-Type": "application/json", "Authorization": "Bearer secret-token"},
        timeout=2,
    )


@pytest.mark.parametrize(
    "addresses, expected_code",
    [
        (["127.0.0.1"], "unsafe_address"),
        (["169.254.169.254"], "metadata_address"),
        (["93.184.216.34", "10.0.0.1"], "mixed_dns_answers"),
    ],
)
def test_unsafe_callback_destinations_are_rejected_before_connect(addresses, expected_code):
    resolver = Mock()
    resolver.resolve.return_value = [ResolvedAddress.from_ip(address) for address in addresses]
    connector = Mock()
    client = SafeHTTPSClient(resolver=resolver, connector=connector)

    try:
        with pytest.raises(HTTPSPolicyError) as error:
            client.post("https://callback.example/hook", body="{}")
    finally:
        client.close()

    assert error.value.code == expected_code
    connector.connect.assert_not_called()


# TODO: Remove the _REMOVE_FF tests and their helpers when FF_CALLBACK_SSRF_PROTECTION is removed
def _legacy_response(status_code):
    return Mock(status_code=status_code, elapsed=timedelta(seconds=0.3))


@pytest.fixture
def ssrf_protection_disabled(app_):
    with app_.test_request_context():
        with set_config(app_, "FF_CALLBACK_SSRF_PROTECTION", False):  # TODO: REMOVE WHEN FF_CALLBACK_SSRF_PROTECTION IS REMOVED
            yield


def test_legacy_callback_health_check_follows_redirects_REMOVE_FF(ssrf_protection_disabled, mocker):
    legacy_post = mocker.patch("app.main.validators.requests.post", return_value=_legacy_response(200))
    safe_client = mocker.patch("app.main.validators.SafeHTTPSClient")

    validate_callback_url("https://callback.example/hook", "secret-token")

    assert g.callback_response_time == 0.3
    safe_client.assert_not_called()
    legacy_post.assert_called_once_with(
        url="https://callback.example/hook",
        allow_redirects=True,
        json={"health_check": True},
        headers={"Content-Type": "application/json", "Authorization": "Bearer secret-token"},
        timeout=2,
    )


@pytest.mark.parametrize(
    "url, expected_message",
    [
        ("https://localhost/hook", "Enter a public URL. Localhost URLs cannot be used for callbacks."),
        ("https://sub.localhost./hook", "Enter a public URL. Localhost URLs cannot be used for callbacks."),
        ("https://127.0.0.2/hook", "Enter a public URL. Localhost URLs cannot be used for callbacks."),
        ("https://[::1]/hook", "Enter a public URL. Localhost URLs cannot be used for callbacks."),
        ("https://not a url", "Enter a URL that starts with https://"),
    ],
)
def test_legacy_callback_validation_rejects_url_without_requesting_it_REMOVE_FF(
    ssrf_protection_disabled, mocker, url, expected_message
):
    mocker.patch("app.main.validators.current_service", Mock(id="service-id"))
    legacy_post = mocker.patch("app.main.validators.requests.post")

    with pytest.raises(ValidationError) as error:
        validate_callback_url(url, "secret-token")

    assert str(error.value) == expected_message
    legacy_post.assert_not_called()


@pytest.mark.parametrize("status_code", [400, 404, 499])
def test_legacy_callback_health_check_rejects_4xx_REMOVE_FF(ssrf_protection_disabled, mocker, status_code):
    mocker.patch("app.main.validators.current_service", Mock(id="service-id"))
    mocker.patch("app.main.validators.requests.post", return_value=_legacy_response(status_code))

    with pytest.raises(ValidationError) as error:
        validate_callback_url("https://callback.example/hook", "secret-token")

    assert str(error.value) == (
        f"Check your service is running and not using a proxy we cannot access. Received {status_code} response"
    )


@pytest.mark.parametrize("status_code", [500, 503])
def test_legacy_callback_health_check_accepts_5xx_REMOVE_FF(ssrf_protection_disabled, mocker, status_code):
    mocker.patch("app.main.validators.requests.post", return_value=_legacy_response(status_code))

    validate_callback_url("https://callback.example/hook", "secret-token")

    assert g.callback_response_time == 0.3


def test_legacy_callback_health_check_failure_does_not_log_url_or_exception_REMOVE_FF(ssrf_protection_disabled, app_, mocker):
    mocker.patch("app.main.validators.current_service", Mock(id="service-id"))
    mocker.patch("app.main.validators.requests.post", side_effect=requests.ConnectionError("sensitive details"))
    log_warning = mocker.patch.object(app_.logger, "warning")

    with pytest.raises(ValidationError) as error:
        validate_callback_url("https://callback.example/hook", "secret-token")

    assert str(error.value) == "Check your service is running and not using a proxy we cannot access. Received unknown response"
    log_warning.assert_called_once_with(
        "Unable to create callback for service: service-id Error: Callback URL health check failed: ConnectionError"
    )
