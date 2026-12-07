import json
from datetime import datetime
from unittest import mock

import pytest
from app.pending_password_reset import SESSION_KEY
from flask import url_for
from itsdangerous import SignatureExpired
from notifications_utils.url_safe_token import generate_token

from tests.conftest import decoded_session_cookie, url_for_endpoint_with_token


def test_should_render_new_password_template(
    app_,
    client,
    api_user_active,
    mock_login,
    mock_send_verify_code,
    mock_get_user_by_email_request_password_reset,
):
    data = json.dumps(
        {
            "email": api_user_active["email_address"],
            "created_at": str(datetime.utcnow()),
            "password_expired": False,
        }
    )
    token = generate_token(data, app_.config["SECRET_KEY"])

    response = client.get(url_for_endpoint_with_token(".new_password", token=token))
    assert response.status_code == 200
    assert "Your password must have:" in response.get_data(as_text=True)


def test_should_return_404_when_email_address_does_not_exist(
    app_,
    client,
    mock_get_user_by_email_not_found,
):
    data = json.dumps({"email": "no_user@d.canada.ca", "created_at": str(datetime.utcnow())})
    token = generate_token(data, app_.config["SECRET_KEY"])
    response = client.get(url_for_endpoint_with_token(".new_password", token=token))
    assert response.status_code == 404


def test_should_redirect_to_two_factor_when_password_reset_is_successful(
    app_,
    client,
    mock_get_user_by_email_request_password_reset,
    mock_login,
    mock_send_verify_code,
    mock_reset_failed_login_count,
):
    user = mock_get_user_by_email_request_password_reset.return_value
    data = json.dumps({"email": user["email_address"], "created_at": str(datetime.utcnow())})
    token = generate_token(data, app_.config["SECRET_KEY"])
    response = client.post(
        url_for_endpoint_with_token(".new_password", token=token),
        data={"new_password": "a-new_password"},
    )
    assert response.status_code == 302
    assert response.location == url_for(".two_factor_sms_sent")
    mock_get_user_by_email_request_password_reset.assert_called_once_with(user["email_address"])


def test_should_redirect_index_if_user_has_already_changed_password(
    app_,
    client,
    mock_get_user_by_email_user_changed_password,
    mock_login,
    mock_send_verify_code,
    mock_reset_failed_login_count,
):
    user = mock_get_user_by_email_user_changed_password.return_value
    data = json.dumps({"email": user["email_address"], "created_at": str(datetime.utcnow())})
    token = generate_token(data, app_.config["SECRET_KEY"])
    response = client.post(
        url_for_endpoint_with_token(".new_password", token=token),
        data={"new_password": "a-new_password"},
    )
    assert response.status_code == 302
    assert response.location == url_for(".index")
    mock_get_user_by_email_user_changed_password.assert_called_once_with(user["email_address"])


@pytest.mark.parametrize("password_expired", [True, False])
def test_should_redirect_to_forgot_password_with_flash_message_when_token_is_expired(
    password_expired, app_, client, mock_login, mocker, fake_uuid, client_request, api_user_active
):
    sample_user = api_user_active
    sample_user["is_authenticated"] = False
    sample_user["password_expired"] = password_expired
    sample_user["email_address"] = "test@admin.ca"

    mocker.patch(
        "app.user_api_client.get_user_by_email_or_none",
        return_value=sample_user,
    )
    mocker.patch(
        "app.user_api_client.get_user_by_email",
        return_value=sample_user,
    )
    mocker.patch(
        "app.main.views.new_password.check_token",
        side_effect=SignatureExpired("expired"),
    )
    token = generate_token(json.dumps({"email": sample_user["email_address"]}), app_.config["SECRET_KEY"])

    response = client.get(url_for_endpoint_with_token(".new_password", token=token))

    assert response.status_code == 302
    assert response.location == url_for(".forgot_password")
    if password_expired:
        with client_request.session_transaction() as session:
            assert session["reset_email_address"] == sample_user["email_address"]


def test_should_sign_in_when_password_reset_is_successful_for_email_auth(
    app_,
    client,
    mock_get_user,
    mock_get_user_by_email_request_password_reset,
    mock_login,
    mock_send_verify_code,
    mock_reset_failed_login_count,
    mock_update_user_password,
    mock_get_login_events,
    fake_pending_password_reset_redis,
):
    user = mock_get_user_by_email_request_password_reset.return_value
    user["auth_type"] = "email_auth"
    data = json.dumps({"email": user["email_address"], "created_at": str(datetime.utcnow())})
    token = generate_token(data, app_.config["SECRET_KEY"])

    response = client.post(
        url_for_endpoint_with_token(".new_password", token=token),
        data={"new_password": "a-new_password"},
    )

    assert response.status_code == 302
    assert response.location == url_for(".show_accounts_or_dashboard")
    assert mock_get_user_by_email_request_password_reset.called
    assert mock_reset_failed_login_count.called

    # the log-in flow makes a couple of calls
    mock_get_user.assert_called_once_with(user["id"])
    mock_update_user_password.assert_called_once_with(user["id"], "a-new_password", {"location": None, "user-agent": mock.ANY})

    assert not mock_send_verify_code.called
    assert fake_pending_password_reset_redis == {}
    cookie, decoded = decoded_session_cookie(app_, client)
    assert "a-new_password" not in cookie
    assert "a-new_password" not in json.dumps(decoded, default=str)


def _post_new_password(app_, client, user, password="a-new_password"):
    data = json.dumps({"email": user["email_address"], "created_at": str(datetime.utcnow())})
    token = generate_token(data, app_.config["SECRET_KEY"])
    return client.post(url_for_endpoint_with_token(".new_password", token=token), data={"new_password": password})


def test_password_reset_with_sms_auth_keeps_new_password_out_of_session_cookie(
    app_,
    client,
    mock_get_user,
    mock_get_user_by_email_request_password_reset,
    mock_send_verify_code,
    mock_reset_failed_login_count,
    mock_check_verify_code,
    mock_update_user_password,
    mock_get_services_with_one_service,
    mock_create_event,
    mock_get_security_keys,
    mock_get_login_events,
    fake_pending_password_reset_redis,
):
    user = mock_get_user_by_email_request_password_reset.return_value

    response = _post_new_password(app_, client, user)
    assert response.status_code == 302
    assert response.location == url_for("main.two_factor_sms_sent")

    cookie, decoded = decoded_session_cookie(app_, client)
    assert "a-new_password" not in cookie
    assert "a-new_password" not in json.dumps(decoded, default=str)
    assert set(decoded["user_details"]) == {"id", "email", SESSION_KEY}

    # the record in Redis is encrypted, and isn't keyed by the value in the cookie
    assert len(fake_pending_password_reset_redis) == 1
    [(redis_key, ciphertext)] = fake_pending_password_reset_redis.items()
    assert b"a-new_password" not in ciphertext
    assert decoded["user_details"][SESSION_KEY] not in redis_key

    # resending the code keeps the pending reset
    response = client.get(url_for("main.check_and_resend_verification_code"))
    assert response.status_code == 302
    assert response.location == url_for("main.two_factor_sms_sent")
    assert mock_send_verify_code.call_count == 2
    assert len(fake_pending_password_reset_redis) == 1

    response = client.post(url_for("main.two_factor_sms_sent"), data={"two_factor_code": "12345"})
    assert response.status_code == 302
    assert response.location == url_for("main.show_accounts_or_dashboard")

    mock_update_user_password.assert_called_once_with(user["id"], "a-new_password", {"location": None, "user-agent": mock.ANY})
    assert fake_pending_password_reset_redis == {}
    cookie, decoded = decoded_session_cookie(app_, client)
    assert "a-new_password" not in cookie
    assert "user_details" not in decoded


def test_restarting_password_reset_discards_the_previous_pending_password(
    app_,
    client,
    mock_get_user_by_email_request_password_reset,
    mock_send_verify_code,
    mock_reset_failed_login_count,
    fake_pending_password_reset_redis,
):
    user = mock_get_user_by_email_request_password_reset.return_value

    _post_new_password(app_, client, user, password="first-new_password")
    first_redis_keys = set(fake_pending_password_reset_redis)
    _, first_session = decoded_session_cookie(app_, client)

    _post_new_password(app_, client, user, password="second-new_password")
    _, second_session = decoded_session_cookie(app_, client)

    assert len(fake_pending_password_reset_redis) == 1
    assert set(fake_pending_password_reset_redis).isdisjoint(first_redis_keys)
    assert first_session["user_details"][SESSION_KEY] != second_session["user_details"][SESSION_KEY]
