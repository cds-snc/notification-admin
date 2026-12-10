import json
from datetime import datetime

from flask import (
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_babel import _
from itsdangerous import SignatureExpired, URLSafeTimedSerializer
from notifications_utils.url_safe_token import check_token

from app.config import get_secret_keys
from app.main import main
from app.main.forms import NewPasswordForm
from app.main.views.two_factor import (
    PASSWORD_RESET_TOKEN,
    PASSWORD_RESET_TWO_FACTOR_PASSED,
    log_in_user,
)
from app.models.user import User
from app.utils import _constructLoginData


@main.route("/new-password/<path:token>", methods=["GET", "POST"])
def new_password(token):
    try:
        token_data_no_checks = URLSafeTimedSerializer("").loads_unsafe(token)[1]
        token_data = check_token(
            token=token,
            secret=get_secret_keys(current_app.config),
            max_age_seconds=current_app.config["EMAIL_EXPIRY_SECONDS"],
        )
    except SignatureExpired:
        email_address = json.loads(token_data_no_checks).get("email")
        user = User.from_email_address_or_none(email_address) if email_address else None
        if user and user.password_expired:
            session["reset_email_address"] = email_address
            flash(_("The link in the email we sent you has expired"))
        else:
            flash(_("The security code in the email we sent you has expired. Enter your email address to re-send."))

        return redirect(url_for(".forgot_password"))

    email_address = json.loads(token_data)["email"]
    user = User.from_email_address(email_address)
    if user.password_changed_at and datetime.strptime(user.password_changed_at, "%Y-%m-%d %H:%M:%S.%f") > datetime.strptime(
        json.loads(token_data)["created_at"], "%Y-%m-%d %H:%M:%S.%f"
    ):
        flash(_("The security code in the email has already been used"))
        return redirect(url_for("main.index"))

    form = NewPasswordForm()

    # Users who don't sign in with email pass 2FA before choosing a new password, so we never have to
    # hold the new password while we wait for 2FA. Email auth users have just proven they own the inbox.
    if user.auth_type != "email_auth" and not _has_passed_two_factor_for_password_reset(user, token):
        if request.method == "POST":
            user.reset_failed_login_count()
            session["user_details"] = {"id": user.id, "email": user.email_address, PASSWORD_RESET_TOKEN: token}
            user.send_verify_code()
            return redirect(url_for("main.two_factor_sms_sent"))
        # Don't send a code on GET: email link scanners open these links
        return render_template("views/new-password-send-code.html")

    if form.validate_on_submit():
        user.reset_failed_login_count()
        user.update_password(form.new_password.data, _constructLoginData(request))
        return log_in_user(user.id)
    else:
        return render_template("views/new-password.html", token=token, form=form, user=user)


def _has_passed_two_factor_for_password_reset(user, token):
    user_details = session.get("user_details") or {}
    return (
        user_details.get("id") == user.id
        and user_details.get(PASSWORD_RESET_TOKEN) == token
        and user_details.get(PASSWORD_RESET_TWO_FACTOR_PASSED) is True
    )
