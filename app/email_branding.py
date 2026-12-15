from flask_babel import _
from notifications_utils.email_assets import email_asset_urls

from app.notify_client.email_branding_client import email_branding_client

TEMPLATE_BRANDING_FIELDS = ("header_type", "header_email_branding_id", "footer_type")


def header_choices_and_brandings(service, current_branding_id=None, allow_none=False):
    choices = [("gc_en", _("EN-first - GC signature")), ("gc_fr", _("FR-first - GC signature"))]
    logos = (
        email_branding_client.get_all_email_branding(organisation_id=service.organisation_id) if service.organisation_id else []
    )
    logos = [logo for logo in logos if logo["brand_type"] in ("custom_logo", "custom_logo_with_background_colour")]
    for branding_id in (service.default_header_email_branding_id, current_branding_id):
        if branding_id and not any(str(logo["id"]) == str(branding_id) for logo in logos):
            logos.append(email_branding_client.get_email_branding(branding_id)["email_branding"])
    choices.extend((str(logo["id"]), logo["name"]) for logo in logos)
    if allow_none:
        choices.append(("none", _("No header")))
    return choices, logos


def header_choices(service, current_branding_id=None, allow_none=False):
    choices, _brandings = header_choices_and_brandings(service, current_branding_id, allow_none)
    return choices


def header_selection(value):
    if value in ("gc_en", "gc_fr", "none"):
        return {"header_type": value, "header_email_branding_id": None}
    return {"header_type": "custom", "header_email_branding_id": value}


def service_default_is_no_branding(service):
    if service.default_header_type != "custom" or not service.default_header_email_branding_id:
        return False

    branding = email_branding_client.get_email_branding(service.default_header_email_branding_id)["email_branding"]
    return branding["brand_type"] == "no_branding" and branding["name"] != "canada.ca-fr"


def header_preview_choices(choices, asset_domain, brandings):
    assets = email_asset_urls(asset_domain)
    branding_by_id = {str(branding["id"]): branding for branding in brandings}
    previews = []
    for value, label in choices:
        image_url, image_alt, brand_text = None, label, None
        if value in ("gc_en", "gc_fr"):
            image_url = assets["gc-logo-fr.png" if value == "gc_fr" else "gc-logo-en.png"]
        elif value != "none":
            branding = branding_by_id[value]
            image_url = f"https://{asset_domain}/{branding['logo']}" if branding["logo"] else None
            image_alt = " / ".join(text for text in (branding.get("alt_text_en"), branding.get("alt_text_fr")) if text)
            brand_text = branding.get("text")
        previews.append(
            {"value": value, "label": label, "image_url": image_url, "image_alt": image_alt, "brand_text": brand_text}
        )
    return previews


def legacy_template_branding(service):
    branding = service.email_branding
    return {
        "header_type": "custom" if branding else ("gc_fr" if service.default_branding_is_french else "gc_en"),
        "header_email_branding_id": service.email_branding_id,
        "footer_type": "wordmark"
        if branding is None
        or branding["brand_type"] in ("fip_english", "fip_french", "both_english", "both_french")
        or branding["name"] == "canada.ca-fr"
        else "none",
    }


def branding_options(branding):
    return {
        "fip_banner_english": branding["brand_type"] in ("fip_english", "both_english"),
        "fip_banner_french": branding["brand_type"] in ("fip_french", "both_french"),
        "logo_with_background_colour": branding["brand_type"] == "custom_logo_with_background_colour",
        "brand_colour": branding["colour"],
        "brand_logo": branding["logo"],
        "brand_text": branding["text"],
        "brand_name": branding["name"],
        "alt_text_en": branding["alt_text_en"],
        "alt_text_fr": branding["alt_text_fr"],
    }


def template_header_options(header_type, branding_id):
    if header_type == "custom":
        branding = email_branding_client.get_email_branding(branding_id)["email_branding"]
        return branding_options(branding)
    return {
        "fip_banner_english": header_type == "gc_en",
        "fip_banner_french": header_type == "gc_fr",
        "show_header": header_type != "none",
    }
