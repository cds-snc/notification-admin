from flask import session

from app.models.user import User
from app.pending_password_reset import (
    clear_pending_password_reset,
    take_pending_password_reset,
)


class Authenticator:
    def __init__(self, user_id):
        self.user = User.from_id(user_id)

    def __enter__(self) -> User:
        # Raises PendingPasswordResetExpired before we log in if the user came from an expired password reset
        pending_password_reset = take_pending_password_reset(self.user.id)

        # the user will have a new current_session_id set by the API - store it in the cookie for future requests
        session["current_session_id"] = self.user.current_session_id

        if pending_password_reset:
            self.user.update_password(pending_password_reset["password"], pending_password_reset["login_data"])

        self.user.activate()
        self.user.login()

        return self.user

    def __exit__(self, _exec_type, _exec_value, _traceback) -> None:
        # get rid of anything in the session that we don't expect to have been set during register/sign in flow
        clear_pending_password_reset()
        session.pop("user_details", None)
        session.pop("file_uploads", None)
