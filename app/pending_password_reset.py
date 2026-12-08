"""
Holds a new password between the reset form and the 2FA step, without putting it in the session cookie.

The password is encrypted with a random one-time key and stored in Redis. Only the key is kept in the
session cookie, and Redis is looked up by a hash of the key, so neither the cookie nor Redis alone is
enough to recover the password. The Redis record is deleted as soon as it is read, or expires on its own.
"""

import json
from hashlib import sha256

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, session

from app.extensions import redis_client

SESSION_KEY = "pending_password_reset_key"


class PendingPasswordResetExpired(Exception):
    pass


def _redis_key(key):
    return f"pending-password-reset-{sha256(key.encode()).hexdigest()}"


def _ttl_seconds():
    return current_app.config["PENDING_PASSWORD_RESET_TTL_SECONDS"]


def _discard(key):
    redis_client.delete(_redis_key(key))


def _get_and_delete(redis_key):
    if not redis_client.active:
        return None
    # one transaction, so concurrent requests can't both read the record before it is deleted
    try:
        pipe = redis_client.redis_store.pipeline()
        pipe.get(redis_key)
        pipe.delete(redis_key)
        ciphertext, _ = pipe.execute()
    except Exception:
        current_app.logger.exception("Failed to read pending password reset from Redis")
        return None
    return ciphertext


def _pop(key, user_id):
    ciphertext = _get_and_delete(_redis_key(key))
    if ciphertext is None:
        return None
    try:
        data = json.loads(Fernet(key).decrypt(ciphertext, ttl=_ttl_seconds()))
    except (InvalidToken, ValueError):
        return None
    if data.get("user_id") != str(user_id):
        return None
    return data


def start_pending_password_reset(user, password, login_data):
    clear_pending_password_reset()

    key = Fernet.generate_key().decode()
    payload = json.dumps({"user_id": str(user.id), "password": password, "login_data": login_data})
    redis_client.set(
        _redis_key(key),
        Fernet(key).encrypt(payload.encode()),
        ex=_ttl_seconds(),
        raise_exception=True,
    )
    session["user_details"] = {"id": user.id, "email": user.email_address, SESSION_KEY: key}


def take_pending_password_reset(user_id):
    """
    Returns the pending {"password", "login_data"} for this user and deletes it, or None if the user is
    not in the middle of a password reset. Raises PendingPasswordResetExpired if a reset was started but
    its record is gone, so callers don't log the user in without changing their password.
    """
    user_details = session.get("user_details") or {}
    key = user_details.pop(SESSION_KEY, None)
    if key is None:
        return None
    session.modified = True

    data = _pop(key, user_id)
    if data is None:
        raise PendingPasswordResetExpired()
    return data


def apply_pending_password_reset(user, pending_password_reset):
    try:
        user.update_password(pending_password_reset["password"], pending_password_reset["login_data"])
    except Exception:
        # The pending record is already consumed, so end the sign-in. Otherwise a retry would log the user
        # in without changing their password.
        session.pop("user_details", None)
        raise


def clear_pending_password_reset():
    user_details = session.get("user_details") or {}
    key = user_details.pop(SESSION_KEY, None)
    if key is not None:
        session.modified = True
        _discard(key)
