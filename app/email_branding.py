from app.notify_client.email_branding_client import email_branding_client

TEMPLATE_BRANDING_FIELDS = ("header_type", "header_email_branding_id", "footer_type")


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
