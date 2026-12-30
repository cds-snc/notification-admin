import ipaddress
import json
import re
import time

import pwnedpasswords
from flask import current_app, g
from flask_babel import _
from flask_babel import lazy_gettext as _l
from notifications_utils.field import Field
from notifications_utils.recipients import InvalidEmailError, validate_email_address
from notifications_utils.safe_https import HTTPSPolicyError, HTTPSTransportError, SafeHTTPSClient
from notifications_utils.sanitise_text import SanitiseSMS
from wtforms import ValidationError
from wtforms.validators import Email

from app import current_service, formatted_list, service_api_client
from app.main._blocked_passwords import blocked_passwords
from app.utils import Spreadsheet, email_address_ends_with, email_safe, email_safe_name, is_gov_user

# Base64 of 150 UTF-8 bytes keeps the SES From header under 320 chars with a 64-char email_from and a domain up to 35 chars.
SERVICE_NAME_MAX_BYTES = 150


class Blocklist:
    def __init__(self, message=None):
        if not message:
            message = _("This password is not allowed. Try a different password.")
        self.message = message

    def __call__(self, form, field):
        if current_app.config.get("HIPB_ENABLED", None):
            hibp_bad_password_found = False
            # Try 3 times. If the HIPB API is down then fall back to the old banlist.
            for i in range(0, 3):
                try:
                    response = pwnedpasswords.check(field.data)
                    if response > 0:
                        hibp_bad_password_found = True
                        break
                    elif response == 0:
                        return

                except Exception:
                    time.sleep(0.5)
                    pass

            if hibp_bad_password_found:
                raise ValidationError(self.message)

        if field.data in blocked_passwords:
            raise ValidationError(self.message)


class CsvFileValidator:
    def __init__(self, message=_("Not a csv file")):
        self.message = message

    def __call__(self, form, field):
        if not Spreadsheet.can_handle(field.data.filename):
            raise ValidationError(
                "{} {}".format(
                    field.data.filename,
                    _("is not a spreadsheet that GC Notify can read"),
                )
            )


class ValidTeamMemberDomain:
    def __call__(self, form, field):
        if not field.data:
            return
        email_domain = field.data.split("@")[-1]
        # Merge domains from team members and safelisted domains, use set to ensure no duplicates
        safelisted_domains = set(current_app.config.get("REPLY_TO_DOMAINS_SAFELIST", set()))
        valid_domains = g.team_member_email_domains.union(safelisted_domains)

        # Allow the domain if it's in valid_domains OR if it ends with gc.ca
        if email_domain not in valid_domains and not email_domain.endswith(".gc.ca"):
            safelist_domains_to_display = ["canada.ca", "*.gc.ca"]
            safelist_domains_to_display.extend(g.team_member_email_domains)
            message = _("{} is not a government or team email address</br>Use one of the following domains:</br>{}").format(
                email_domain.replace("%", "%%"), "<br>".join([f"@{domain}" for domain in safelist_domains_to_display])
            )

            raise ValidationError(message)


class ValidGovEmail:
    def __call__(self, form, field):
        if not field.data:
            return

        # extract domain name from given email address

        domain = re.search(r"@(.*)$", field.data)

        if domain:
            domain = domain.group(1)
        else:
            domain = ""

        contact_text = _("contact us")
        message = _("{} is not on our list of government domains. If it’s a government email address, {}.").format(
            domain.replace("%", "%%"), contact_text
        )
        if email_address_ends_with(field.data.lower(), current_app.config.get("BLOCKED_SIGNUP_EMAIL_DOMAINS", [])):
            raise ValidationError(message)
        if not is_gov_user(field.data.lower()):
            raise ValidationError(message)


class ValidEmail(Email):
    def __init__(self):
        super().__init__(_l("Enter a valid email address"))

    def __call__(self, form, field):
        if not field.data:
            return

        try:
            validate_email_address(field.data)
        except InvalidEmailError:
            raise ValidationError(_l(self.message))


class NoCommasInPlaceHolders:
    def __init__(self, message=_("You cannot put commas between double brackets")):
        self.message = message

    def __call__(self, form, field):
        if "," in "".join(Field(field.data).placeholders):
            raise ValidationError(self.message)


class OnlySMSCharacters:
    def __call__(self, form, field):
        non_sms_characters = sorted(list(SanitiseSMS.get_non_compatible_characters(field.data)))
        if non_sms_characters:
            raise ValidationError(
                "You can’t use {} in text messages. {} won’t show up properly on everyone’s phones.".format(
                    formatted_list(
                        non_sms_characters,
                        conjunction="or",
                        before_each="",
                        after_each="",
                    ),
                    ("It" if len(non_sms_characters) == 1 else "They"),
                )
            )


class LettersNumbersAndFullStopsOnly:
    regex = re.compile(r"^[a-zA-Z0-9\s\.]+$")

    def __init__(self, message="Use letters and numbers only"):
        self.message = message

    def __call__(self, form, field):
        if field.data and not re.match(self.regex, field.data):
            raise ValidationError(self.message)


class DoesNotStartWithDoubleZero:
    def __init__(self, message="Can't start with 00"):
        self.message = message

    def __call__(self, form, field):
        if field.data and field.data.startswith("00"):
            raise ValidationError(self.message)


class ValidCallbackUrl:
    def __init__(self, message="Enter a URL that starts with https://"):
        self.message = message

    def __call__(self, form, field):
        if field.data:
            validate_callback_url(field.data, form.bearer_token.data)


def validate_callback_url(service_callback_url, bearer_token):
    """Validate a callback URL, with or without SSRF protection depending on FF_CALLBACK_SSRF_PROTECTION.

    Raises:
        ValidationError: If the URL is not accepted as a callback URL.
    """
    # TODO: remove the legacy path when FF_CALLBACK_SSRF_PROTECTION is removed
    if current_app.config["FF_CALLBACK_SSRF_PROTECTION"]:
        _validate_callback_url_with_ssrf_protection(service_callback_url, bearer_token)
    else:
        _validate_callback_url_legacy(service_callback_url, bearer_token)


def _validate_callback_url_with_ssrf_protection(service_callback_url, bearer_token):
    """Validate a callback URL by sending a policy-enforced health-check POST.

    The shared safe HTTPS client validates the URL and all DNS answers immediately
    before connecting, then pins the connection to the validated numeric address.
    3xx and 4xx responses are invalid; 5xx responses are valid because they
    prove that a service is running at the endpoint.

    Args:
        service_callback_url (str): The url to validate.
        bearer_token (str): The bearer token to use in the request, specified by the user requesting callbacks.

    Raises:
        ValidationError: If the URL is rejected by the safe HTTPS policy, the
            health check cannot reach it, or it returns a 3xx or 4xx response.
    """
    try:
        start = time.monotonic()
        with SafeHTTPSClient() as client:
            response = client.post(
                service_callback_url,
                body=json.dumps({"health_check": True}),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {bearer_token}"},
                timeout=2,
            )
        g.callback_response_time = time.monotonic() - start

        if 300 <= response.status_code < 500:
            current_app.logger.warning(
                f"Unable to create callback for service: {current_service.id} Error: Callback URL returned HTTP {response.status_code}"
            )
            raise ValidationError(
                _l("Check your service is running and not using a proxy we cannot access. Received {} response").format(
                    response.status_code
                )
            )

    except HTTPSPolicyError as e:
        current_app.logger.warning(
            f"Unable to create callback for service: {current_service.id} Error: Callback URL rejected by safe HTTPS policy: {e.code}"
        )
        raise ValidationError(_callback_policy_error_message(e.code)) from e
    except HTTPSTransportError as e:
        current_app.logger.warning(
            f"Unable to create callback for service: {current_service.id} Error: Callback URL health check failed: {e.code}"
        )
        raise ValidationError(
            _l("Check your service is running and not using a proxy we cannot access. Received {} response").format("unknown")
        ) from e


def _callback_policy_error_message(code):
    """Return a localized validation message for a safe HTTPS policy code."""
    if code in {"unsafe_address", "metadata_address", "ipv4_mapped_ipv6", "mixed_dns_answers"}:
        return _l("Enter a public URL. Callback URLs cannot point to private or internal addresses.")
    if code in {
        "invalid_url",
        "unsupported_scheme",
        "invalid_host",
        "non_ascii_hostname",
        "invalid_port",
        "userinfo_not_allowed",
    }:
        return _l("Enter a valid HTTPS callback URL.")
    return _l("This callback URL cannot be used. Check the URL and try again.")


# TODO: remove _is_localhost_url and _validate_callback_url_legacy when FF_CALLBACK_SSRF_PROTECTION is removed
def _is_localhost_url(url):
    """Check if a URL references localhost or a loopback address."""
    try:
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").rstrip(".")
        if hostname == "localhost" or hostname.endswith(".localhost"):
            return True
        try:
            return ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            return False
    except Exception:
        return False


def _validate_callback_url_legacy(service_callback_url, bearer_token):
    """Validates a callback URL, checking that it is https and by sending a POST request to the URL with a health_check parameter.
    4xx responses are considered invalid. 5xx responses are considered valid as it indicates there is at least a service running
    at the URL, and we are sending a payload that the service will not understand.

    Args:
        service_callback_url (str): The url to validate.
        bearer_token (str): The bearer token to use in the request, specified by the user requesting callbacks.

    Raises:
        ValidationError: If the URL is rejected by the safe HTTPS policy, the
            health check cannot reach it, or it returns a 3xx or 4xx response.
    """
    if _is_localhost_url(service_callback_url):
        current_app.logger.warning(
            f"Unable to create callback for service: {current_service.id} Error: Localhost callback URLs are not allowed"
        )
        raise ValidationError(_l("Enter a public URL. Localhost URLs cannot be used for callbacks."))

    if not validators.url(service_callback_url):
        current_app.logger.warning(
            f"Unable to create callback for service: {current_service.id} Error: Invalid callback URL format"
        )
        raise ValidationError(_l("Enter a URL that starts with https://"))

    try:
        start = time.monotonic()
        with SafeHTTPSClient() as client:
            response = client.post(
                service_callback_url,
                body=json.dumps({"health_check": True}),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {bearer_token}"},
                timeout=2,
            )
        g.callback_response_time = time.monotonic() - start

        if 300 <= response.status_code < 500:
            current_app.logger.warning(
                f"Unable to create callback for service: {current_service.id} Error: Callback URL returned HTTP {response.status_code}"
            )
            raise ValidationError(
                _l("Check your service is running and not using a proxy we cannot access. Received {} response").format(
                    response.status_code
                )
            )

    except HTTPSPolicyError as e:
        current_app.logger.warning(
            f"Unable to create callback for service: {current_service.id} Error: Callback URL health check failed: {type(e).__name__}"
        )
        raise ValidationError(
            _l("Check your service is running and not using a proxy we cannot access. Received {} response").format(
                getattr(e.response, "status_code", "unknown")
            )
        ) from e


def validate_email_from(form, field):
    if email_safe(field.data) != field.data.lower():
        # fix their data instead of only warning them
        field.data = email_safe(field.data)
    if len(field.data) == 0:
        # the field became empty after sanitisation
        raise ValidationError(_l("This cannot be empty"))
    if len(field.data) > 64:
        raise ValidationError(_l("This cannot exceed 64 characters in length"))
    # this filler is used because service id is not available when validating a new service to be created
    service_id = getattr(form, "service_id", current_app.config["NOTIFY_BAD_FILLER_UUID"])
    unique_name = service_api_client.is_service_email_from_unique(service_id, field.data)
    if not unique_name:
        raise ValidationError(_l("This email address is already in use"))


def validate_service_name(form, field):
    if len(field.data.encode("utf-8")) > SERVICE_NAME_MAX_BYTES:
        raise ValidationError(_l("This cannot exceed 150 characters in length."))
    if field.data != email_safe_name(field.data):
        raise ValidationError(_l("Make sure we formatted your email address correctly."))
    service_id = getattr(form, "service_id", current_app.config["NOTIFY_BAD_FILLER_UUID"])
    unique_name = service_api_client.is_service_name_unique(
        service_id,
        field.data,
    )
    if not unique_name:
        raise ValidationError(_l("This service name is already in use"))
