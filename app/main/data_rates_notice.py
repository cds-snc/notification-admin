"""Data rates notice form support for SMS templates.

The notices and the content helpers live in notifications_utils so they are shared with the API.
"""

from flask import current_app
from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from notifications_utils.data_rates_notice import (
    DATA_RATES_NOTICE_DEFAULT,
    DATA_RATES_NOTICE_NONE,
    DATA_RATES_NOTICES,
    add_data_rates_notice,
    contains_link,
    split_data_rates_notice,
)
from notifications_utils.field import Field
from wtforms import SelectField, ValidationError

DATA_RATES_NOTICE_LANGUAGES = {
    "en_fr": _l("Bilingual, English first"),
    "fr_en": _l("Bilingual, French first"),
    "en": _l("English"),
    "fr": _l("French"),
}


def get_data_rates_notice_choices():
    # Prefix each notice with its language so the options can be told apart, especially by screen reader users
    return [
        (key, _l("{language}: {notice}").format(language=DATA_RATES_NOTICE_LANGUAGES[key], notice=notice))
        for key, notice in DATA_RATES_NOTICES.items()
    ] + [(DATA_RATES_NOTICE_NONE, _l("No data rates note"))]


def _split_data_rates_notice(content):
    return split_data_rates_notice((content or "").replace("\r\n", "\n"))


def get_unconfirmed_link_variables(content, original_content=None):
    """Return placeholders requiring user confirmation that they will never contain a link.

    Returns an empty list when the feature flag is off, the content already includes a data rates
    notice, contains no placeholders, or (on edit) no placeholders were added and no existing
    data rates notice was removed.
    """
    # TODO: remove this check once FF_DATA_RATES_NOTICE is removed
    if not current_app.config.get("FF_DATA_RATES_NOTICE"):
        return []

    body, notice_key = _split_data_rates_notice(content)
    if notice_key is not None:
        return []

    placeholders = list(Field(body).placeholders)
    if not placeholders:
        return []

    if original_content is None:
        return placeholders

    original_body, original_notice_key = _split_data_rates_notice(original_content)
    original_placeholders = Field(original_body).placeholders
    notice_removed = original_notice_key is not None
    placeholders_added = any(placeholder not in original_placeholders for placeholder in placeholders)

    if notice_removed or placeholders_added:
        return placeholders

    return []


class ConfirmDataRatesNoticeForm(FlaskForm):
    DATA_RATES_NOTICES = DATA_RATES_NOTICES

    data_rates_notice = SelectField(_l("Data rates note"), default=DATA_RATES_NOTICE_NONE)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.data_rates_notice.choices = get_data_rates_notice_choices()


class DataRatesNoticeFormMixin:
    """Adds a data rates notice select to a form with a `template_content` field.

    The notice is split out of the content for editing, and appended back to it once the form validates.
    """

    DATA_RATES_NOTICES = DATA_RATES_NOTICES

    data_rates_notice = SelectField(_l("Data rates note"), default=DATA_RATES_NOTICE_DEFAULT)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # TODO: remove this check (and the related ones below) once FF_DATA_RATES_NOTICE is removed
        if not current_app.config.get("FF_DATA_RATES_NOTICE"):
            del self.data_rates_notice
            return
        self.data_rates_notice.choices = get_data_rates_notice_choices()
        # When the select was not submitted (initial page load, or a re-post of the full content),
        # split the notice out of the content.
        if not self.data_rates_notice.raw_data:
            body, notice_key = _split_data_rates_notice(self.template_content.data)
            self.template_content.data = body
            if notice_key:
                self.data_rates_notice.data = notice_key
            elif kwargs.get("id") and not contains_link(body):
                # Keep existing templates without a notice unchanged
                self.data_rates_notice.data = DATA_RATES_NOTICE_NONE
            else:
                self.data_rates_notice.data = DATA_RATES_NOTICE_DEFAULT

    def validate_data_rates_notice(self, field):
        if field.data == DATA_RATES_NOTICE_NONE and contains_link(self.template_content.data):
            raise ValidationError(_l("Add a data rates note when your message contains a link"))

    def validate(self, extra_validators=None):
        if not super().validate(extra_validators):
            return False
        if self.data_rates_notice is None:
            return True
        # Merge the notice into the content so it is saved and previewed as part of the message
        body = _split_data_rates_notice(self.template_content.data)[0]
        self.template_content.data = add_data_rates_notice(body, self.data_rates_notice.data)
        return True

    @property
    def editor_content(self):
        if self.data_rates_notice is None:
            return self.template_content.data
        return _split_data_rates_notice(self.template_content.data)[0]

    @property
    def has_data_rates_notice(self):
        return self.data_rates_notice is not None and self.data_rates_notice.data in DATA_RATES_NOTICES
