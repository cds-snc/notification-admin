from unittest.mock import Mock

import pytest
from app.pending_password_reset import (
    SESSION_KEY,
    PendingPasswordResetExpired,
    clear_pending_password_reset,
    start_pending_password_reset,
    take_pending_password_reset,
)
from flask import session
from freezegun import freeze_time

USER = Mock(id="6ce466d0-fd6a-11e5-82f5-e0accb9d11a6", email_address="test@user.canada.ca")


def test_start_stores_only_an_encrypted_record_in_redis(app_, fake_pending_password_reset_redis):
    with app_.test_request_context():
        start_pending_password_reset(USER, "a-new_password", {"location": None})

        key = session["user_details"][SESSION_KEY]
        assert session["user_details"] == {"id": USER.id, "email": USER.email_address, SESSION_KEY: key}

    [(redis_key, ciphertext)] = fake_pending_password_reset_redis.items()
    assert redis_key.startswith("pending-password-reset-")
    assert key not in redis_key
    assert b"a-new_password" not in ciphertext


def test_start_sets_redis_ttl(app_, mocker):
    redis = mocker.patch("app.pending_password_reset.redis_client")
    with app_.test_request_context():
        start_pending_password_reset(USER, "a-new_password", {})

    assert redis.set.call_args.kwargs["ex"] == app_.config["PENDING_PASSWORD_RESET_TTL_SECONDS"] == 3600
    assert redis.set.call_args.kwargs["raise_exception"] is True


def test_take_returns_pending_password_once(app_, fake_pending_password_reset_redis):
    with app_.test_request_context():
        start_pending_password_reset(USER, "a-new_password", {"location": None})

        assert take_pending_password_reset(USER.id) == {
            "user_id": USER.id,
            "password": "a-new_password",
            "login_data": {"location": None},
        }
        assert SESSION_KEY not in session["user_details"]
        assert fake_pending_password_reset_redis == {}
        assert take_pending_password_reset(USER.id) is None


def test_take_returns_none_when_no_reset_is_pending(app_, fake_pending_password_reset_redis):
    with app_.test_request_context():
        assert take_pending_password_reset(USER.id) is None
        session["user_details"] = {"id": USER.id, "email": USER.email_address}
        assert take_pending_password_reset(USER.id) is None


@pytest.mark.parametrize(
    "break_record",
    [
        pytest.param(lambda store: store.clear(), id="redis record gone"),
        pytest.param(lambda store: None, id="wrong user"),
        pytest.param(lambda store: session["user_details"].update({SESSION_KEY: "not-a-key"}), id="malformed key"),
        pytest.param(
            lambda store: session["user_details"].update({SESSION_KEY: "A" * 43 + "="}),
            id="different key",
        ),
    ],
)
def test_take_raises_when_pending_reset_cannot_be_used(app_, fake_pending_password_reset_redis, break_record):
    with app_.test_request_context():
        start_pending_password_reset(USER, "a-new_password", {})
        break_record(fake_pending_password_reset_redis)

        with pytest.raises(PendingPasswordResetExpired):
            take_pending_password_reset("some-other-user-id")
        assert SESSION_KEY not in session["user_details"]


def test_take_raises_when_record_is_older_than_ttl(app_, fake_pending_password_reset_redis):
    with app_.test_request_context():
        with freeze_time("2026-12-07 12:00:00"):
            start_pending_password_reset(USER, "a-new_password", {})

        with freeze_time("2026-12-07 13:00:01"), pytest.raises(PendingPasswordResetExpired):
            take_pending_password_reset(USER.id)


def test_clear_deletes_redis_record_and_session_key(app_, fake_pending_password_reset_redis):
    with app_.test_request_context():
        start_pending_password_reset(USER, "a-new_password", {})

        clear_pending_password_reset()

        assert fake_pending_password_reset_redis == {}
        assert session["user_details"] == {"id": USER.id, "email": USER.email_address}

        # no-op when nothing is pending
        clear_pending_password_reset()
        session.pop("user_details")
        clear_pending_password_reset()
