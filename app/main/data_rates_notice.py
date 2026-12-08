"""Data rates notice for SMS templates.

Canadian carriers require text messages that contain a link to include a data rates note.
The selected note is stored at the end of the template content.
"""

import re

from flask import current_app
from flask_babel import lazy_gettext as _l
from wtforms import SelectField, ValidationError

DATA_RATES_NOTICE_NONE = "none"
DATA_RATES_NOTICE_DEFAULT = "en_fr"
DATA_RATES_NOTICES = {
    "en_fr": "Data rates apply. Frais de données s'appliquent.",
    "fr_en": "Frais de données s'appliquent. Data rates apply.",
    "en": "Data rates apply.",
    "fr": "Frais de données s'appliquent.",
}
DATA_RATES_NOTICE_LANGUAGES = {
    "en_fr": _l("Bilingual, English first"),
    "fr_en": _l("Bilingual, French first"),
    "en": _l("English"),
    "fr": _l("French"),
}
DATA_RATES_NOTICE_SEPARATOR = "\n\n"

# Phones also turn bare domains such as "example.com" into links. To avoid flagging typos like
# "Hello.World", only these endings and 2-letter (country code) endings count as a domain.
LINK_TLDS = (
    "com",
    "org",
    "net",
    "edu",
    "gov",
    "mil",
    "int",
    "info",
    "biz",
    "app",
    "dev",
    "online",
    "site",
    "xyz",
    "shop",
    "store",
    "tech",
    "cloud",
    "page",
    "link",
    "live",
    "news",
    "blog",
)
_DOMAIN_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
LINK_REGEX = re.compile(
    r"https?://\S"
    # A bare domain that is not part of an email address, a longer word or a longer domain
    rf"|(?<![\w@.-])(?:{_DOMAIN_LABEL}\.)+(?:{'|'.join(LINK_TLDS)}|[a-z]{{2}})(?![\w-])",
    re.IGNORECASE,
)


def contains_link(content):
    return bool(LINK_REGEX.search(content or ""))


def split_data_rates_notice(content):
    """Return (body, notice_key) where notice_key is None if content does not end with a data rates notice."""
    stripped = (content or "").rstrip()
    # Check longest notices first so a bilingual notice is not mistaken for a single-language one
    for key, notice in sorted(DATA_RATES_NOTICES.items(), key=lambda item: len(item[1]), reverse=True):
        if stripped.endswith(notice):
            return stripped[: -len(notice)].rstrip(), key
    return content or "", None


def add_data_rates_notice(body, notice_key):
    notice = DATA_RATES_NOTICES.get(notice_key)
    if not notice:
        return body
    return f"{body.rstrip()}{DATA_RATES_NOTICE_SEPARATOR}{notice}"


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
        # Prefix each notice with its language so the options can be told apart, especially by screen reader users
        self.data_rates_notice.choices = [
            (key, _l("{language}: {notice}").format(language=DATA_RATES_NOTICE_LANGUAGES[key], notice=notice))
            for key, notice in DATA_RATES_NOTICES.items()
        ] + [(DATA_RATES_NOTICE_NONE, _l("No data rates note"))]
        # When the select was not submitted (initial page load, or a re-post of the full content),
        # split the notice out of the content.
        if not self.data_rates_notice.raw_data:
            body, notice_key = split_data_rates_notice(self.template_content.data)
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
        body = split_data_rates_notice(self.template_content.data)[0]
        self.template_content.data = add_data_rates_notice(body, self.data_rates_notice.data)
        return True

    @property
    def editor_content(self):
        if self.data_rates_notice is None:
            return self.template_content.data
        return split_data_rates_notice(self.template_content.data)[0]

    @property
    def has_data_rates_notice(self):
        return self.data_rates_notice is not None and self.data_rates_notice.data in DATA_RATES_NOTICES
