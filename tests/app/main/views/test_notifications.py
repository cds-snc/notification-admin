import base64
from datetime import datetime
from functools import partial
from unittest.mock import mock_open

import pytest
from app.utils import get_logo_cdn_domain
from flask import url_for
from freezegun import freeze_time
from notifications_python_client.errors import APIError, HTTPError
from notifications_utils.email_assets import email_asset_urls
from PyPDF2.utils import PdfReadError

from tests.conftest import (
    SERVICE_ONE_ID,
    create_active_caseworking_user,
    create_active_user_with_permissions,
    create_email_branding,
    mock_get_notification,
    normalize_spaces,
    set_config,
)
from tests.conftest import (
    create_notification as create_notification_without_branding,
)


def create_notification(*args, **kwargs):
    notification = create_notification_without_branding(*args, **kwargs)
    if notification["template"]["template_type"] == "email":
        notification["template"].update(
            {
                "header_type": None,
                "header_email_branding_id": None,
                "footer_type": None,
            }
        )
    return notification


@pytest.mark.parametrize("embedded_branding", [False, True])
@pytest.mark.parametrize("footer_type", ["wordmark", "none"])
def test_notification_preview_uses_sent_template_branding(
    app_, client_request, mocker, service_one, fake_uuid, embedded_branding, footer_type
):
    service_one["default_header_type"] = "custom"
    service_one["default_header_email_branding_id"] = "new-default-logo"
    notification = create_notification_without_branding(template_type="email", content="Sent body ((name))")
    notification["template"]["version"] = 3
    branding = {
        "header_type": "custom",
        "header_email_branding_id": "sent-logo",
        "footer_type": footer_type,
    }
    if embedded_branding:
        notification["template"].update(branding)
    mocker.patch("app.notification_api_client.get_notification", return_value=notification)
    get_version = mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": {**branding, "content": "Different body"}},
    )
    get_email_branding = mocker.patch(
        "app.email_branding.email_branding_client.get_email_branding",
        side_effect=lambda branding_id: create_email_branding(branding_id, {"logo": f"{branding_id}.png"}),
    )

    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get("main.view_notification", service_id=service_one["id"], notification_id=fake_uuid)

    assert page.find("img", alt="Alt text english / Alt text french")["src"] == (f"https://{get_logo_cdn_domain()}/sent-logo.png")
    get_email_branding.assert_called_once_with("sent-logo")
    images = [image["src"] for image in page.select(".email-message-body img")]
    assert (email_asset_urls(get_logo_cdn_domain())["canada-logo.png"] in images) is (footer_type == "wordmark")
    assert "Sent body Jo" in page.text
    assert "Different body" not in page.text
    if embedded_branding:
        get_version.assert_not_called()
    else:
        get_version.assert_called_once_with(service_one["id"], notification["template"]["id"], 3)


def test_notification_preview_preserves_present_branding_when_filling_missing_fields(
    app_, client_request, mocker, service_one, fake_uuid
):
    notification = create_notification_without_branding(template_type="email")
    notification["template"]["header_type"] = "none"
    mocker.patch("app.notification_api_client.get_notification", return_value=notification)
    get_version = mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={
            "data": {
                "header_type": "custom",
                "header_email_branding_id": "sent-logo",
                "footer_type": "wordmark",
            }
        },
    )
    mocker.patch(
        "app.email_branding.email_branding_client.get_email_branding",
        return_value=create_email_branding("sent-logo"),
    )

    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get("main.view_notification", service_id=service_one["id"], notification_id=fake_uuid)

    assert page.find("img", alt="Alt text english / Alt text french") is None
    assert email_asset_urls(get_logo_cdn_domain())["canada-logo.png"] in [
        image["src"] for image in page.select(".email-message-body img")
    ]
    get_version.assert_called_once_with(service_one["id"], notification["template"]["id"], notification["template"]["version"])


# TODO: Remove this test when FF_TEMPLATE_EMAIL_BRANDING is removed
def test_notification_preview_preserves_legacy_branding_REMOVE_FF(app_, client_request, mocker, service_one, fake_uuid):
    notification = create_notification_without_branding(template_type="email")
    mocker.patch("app.notification_api_client.get_notification", return_value=notification)
    get_version = mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": {"header_type": None, "header_email_branding_id": None, "footer_type": None}},
    )

    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", False):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get("main.view_notification", service_id=service_one["id"], notification_id=fake_uuid)

    images = [image["src"] for image in page.select(".email-message-body img")]
    assets = email_asset_urls(get_logo_cdn_domain())
    assert assets["gc-logo-en.png"] in images
    assert assets["canada-logo.png"] in images
    get_version.assert_not_called()


def test_notification_preview_preserves_legacy_branding_with_feature_enabled(
    app_, client_request, mocker, service_one, fake_uuid
):
    notification = create_notification_without_branding(template_type="email")
    mocker.patch("app.notification_api_client.get_notification", return_value=notification)
    get_version = mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": {"header_type": None, "header_email_branding_id": None, "footer_type": None}},
    )

    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get("main.view_notification", service_id=service_one["id"], notification_id=fake_uuid)

    images = [image["src"] for image in page.select(".email-message-body img")]
    assets = email_asset_urls(get_logo_cdn_domain())
    assert assets["gc-logo-en.png"] in images
    assert assets["canada-logo.png"] in images
    get_version.assert_called_once_with(service_one["id"], notification["template"]["id"], notification["template"]["version"])


@pytest.mark.parametrize(
    "key_type, notification_status, provider_response, feedback_reason, expected_status",
    [
        (None, "created", None, None, "In transit"),
        (None, "sending", None, None, "In transit"),
        (None, "delivered", None, None, "Delivered"),
        (None, "failed", None, None, "Failed"),
        (
            None,
            "temporary-failure",
            "Phone carrier is currently unreachable/unavailable",
            None,
            "Phone carrier is currently unreachable/unavailable",
        ),
        (None, "permanent-failure", "Phone number is opted out", None, "Phone number is opted out"),
        (None, "technical-failure", "Unknown sending error", None, "Unknown sending error"),
        (
            None,
            "technical-failure",
            "Blocked as spam by phone carrier",
            None,
            "Blocked as spam by phone carrier",
        ),
        (
            None,
            "permanent-failure",
            "The email address is on the GC Notify suppression list",
            None,
            "The email address is on the GC Notify suppression list",
        ),
        (
            None,
            "permanent-failure",
            "Email address is on our email provider suppression list",
            None,
            "Email address is on our email provider suppression list",
        ),
        (
            None,
            "provider-failure",
            None,
            "NO_ORIGINATION_IDENTITIES_FOUND",
            "GC Notify cannot send text messages to some international numbers",
        ),
        (
            None,
            "provider-failure",
            None,
            "DESTINATION_COUNTRY_BLOCKED",
            "GC Notify cannot send text messages to some international numbers",
        ),
        (
            None,
            "temporary-failure",
            "Email was rejected because of its attachments",
            None,
            "Email was rejected because of its attachments",
        ),
        ("team", "delivered", None, None, "Delivered"),
        ("live", "delivered", None, None, "Delivered"),
        ("test", "sending", None, None, "In transit (test)"),
        ("test", "delivered", None, None, "Delivered (test)"),
        ("test", "permanent-failure", "Phone number is opted out", None, "Phone number is opted out (test)"),
        (None, "temporary-failure", "Phone carrier has blocked this message", None, "Phone carrier has blocked this message"),
    ],
)
@pytest.mark.parametrize(
    "user",
    [
        create_active_user_with_permissions(),
        create_active_caseworking_user(),
    ],
)
@freeze_time("2016-01-01 11:09:00.061258")
def test_notification_status_page_shows_details_new_statuses(
    client_request,
    mocker,
    mock_has_no_jobs,
    service_one,
    fake_uuid,
    user,
    key_type,
    notification_status,
    provider_response,
    feedback_reason,
    expected_status,
    app_,
):
    mocker.patch("app.user_api_client.get_user", return_value=user)

    notification = create_notification(
        notification_status=notification_status,
        notification_provider_response=provider_response,
        feedback_reason=feedback_reason,
        key_type=key_type,
    )
    _mock_get_notification = mocker.patch("app.notification_api_client.get_notification", return_value=notification)

    page = client_request.get(
        "main.view_notification",
        service_id=service_one["id"],
        notification_id=fake_uuid,
    )

    assert normalize_spaces(page.select(".sms-message-recipient")[0].text) == ("To: 6502532222")
    assert normalize_spaces(page.select(".sms-message-wrapper")[0].text) == ("service one: hello Jo")
    assert normalize_spaces(page.select(".ajax-block-container p")[0].text) == (expected_status)

    _mock_get_notification.assert_called_with(service_one["id"], fake_uuid)


@pytest.mark.parametrize(
    "template_redaction_setting, expected_content",
    [
        (False, "service one: hello Jo"),
        (True, "service one: hello hidden"),
    ],
)
@freeze_time("2016-01-01 11:09:00.061258")
def test_notification_status_page_respects_redaction(
    client_request,
    mocker,
    service_one,
    fake_uuid,
    template_redaction_setting,
    expected_content,
):
    _mock_get_notification = mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(redact_personalisation=template_redaction_setting),
    )

    page = client_request.get(
        "main.view_notification",
        service_id=service_one["id"],
        notification_id=fake_uuid,
    )

    assert normalize_spaces(page.select(".sms-message-wrapper")[0].text) == expected_content

    _mock_get_notification.assert_called_with(
        service_one["id"],
        fake_uuid,
    )


@pytest.mark.parametrize(
    "with_attachments, expected_attachments",
    [
        (True, True),
        (False, False),
    ],
)
def test_notification_status_page_shows_attachments(
    client_request,
    mocker,
    service_one,
    fake_uuid,
    with_attachments,
    expected_attachments,
):
    personalisation = {
        "name": "Jo",
        "poster_link": {
            "document": {
                "sending_method": "link",
                "filename": "test.pdf",
                "file_size": 694807,
                "url": "https://example.com/test.pdf",
            }
        },
        "poster": {
            "document": {
                "sending_method": "attach",
                "filename": "poster.pdf",
                "file_size": 694807,
                "url": "https://example.com/poster.pdf",
            }
        },
        "poster2": {
            "document": {
                "sending_method": "attach",
                "filename": "poster2.pdf",
                "file_size": 1305213,
                "url": "https://example.com/poster2.pdf",
            }
        },
    }
    if not with_attachments:
        del personalisation["poster"]
        del personalisation["poster2"]

    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(template_type="email", personalisation=personalisation),
    )

    page = client_request.get(
        "main.view_notification",
        service_id=service_one["id"],
        notification_id=fake_uuid,
    )

    if expected_attachments:
        assert "Attachments" in [h2.text for h2 in page.select("h2")]
        assert "poster.pdf — 694.8 kB" in str(page)
        assert "poster2.pdf — 1.3 MB" in str(page)
        assert "test.pdf" not in str(page)
    else:
        assert "Attachments" not in [h2.text for h2 in page.select("h2")]


def test_notification_status_page_shows_attachments_with_links(
    client_request,
    mocker,
    service_one,
    fake_uuid,
):
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(
            content="Download it ((poster_link))",
            template_type="email",
            personalisation={
                "poster_link": {
                    "document": {
                        "sending_method": "link",
                        "url": "https://example.com/test.pdf",
                    }
                },
            },
        ),
    )

    page = client_request.get(
        "main.view_notification",
        service_id=service_one["id"],
        notification_id=fake_uuid,
    )

    assert "Download it https://example.com/test.pdf" in page.select_one(".email-message-body").text


def test_notification_status_page_prefers_personalisation_attachments_over_template_attachments_when_just_sent(
    client_request,
    mocker,
    service_one,
    fake_uuid,
):
    notification = create_notification(
        template_type="email",
        personalisation={
            "poster": {
                "document": {
                    "sending_method": "attach",
                    "filename": "poster.pdf",
                    "file_size": 694807,
                    "url": "https://example.com/poster.pdf",
                }
            }
        },
    )
    notification["template"]["files"] = [{"name": "admin-file.pdf", "file_size": 694807}]

    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=notification,
    )
    mocker.patch(
        "app.models.service.Service.get_template_attachments",
        return_value=[{"name": "admin-file.pdf", "file_size": 694807, "status": "uploaded"}],
    )

    page = client_request.get(
        "main.view_notification",
        service_id=service_one["id"],
        notification_id=fake_uuid,
        just_sent=True,
    )

    assert "poster.pdf — 694.8 kB" in str(page)
    assert "admin-file.pdf" not in str(page)


def test_notification_status_page_shows_historical_template_attach_from_personalisation(
    client_request,
    mocker,
    service_one,
    fake_uuid,
    app_,
):
    # The API embeds template-level file attachments into personalisation with
    # sending_method="template_attach" when the notification is sent.
    notification = create_notification(
        template_type="email",
        personalisation={
            "name": "Jo",
            "_file_0": {
                "document": {
                    "sending_method": "template_attach",
                    "filename": "historical-file.pdf",
                    "file_size": 694807,
                    "url": "https://example.com/historical-file.pdf",
                }
            },
        },
    )

    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=notification,
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [service_one["id"]]):
        page = client_request.get(
            "main.view_notification",
            service_id=service_one["id"],
            notification_id=fake_uuid,
        )

    assert "Attachments" in [h2.text for h2 in page.select("h2")]
    assert "historical-file.pdf — 694.8 kB" in str(page)


def test_notification_status_page_does_not_call_live_api_for_historical_view(
    client_request,
    mocker,
    service_one,
    fake_uuid,
):
    # Historical views should never call the live template attachments API;
    # they rely solely on personalisation data recorded at send time.
    notification = create_notification(template_type="email", personalisation={"name": "Jo"})

    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=notification,
    )
    mock_get_attachments = mocker.patch(
        "app.models.service.Service.get_template_attachments",
        return_value=[{"name": "live-file.pdf", "file_size": 694807, "status": "uploaded"}],
    )

    page = client_request.get(
        "main.view_notification",
        service_id=service_one["id"],
        notification_id=fake_uuid,
    )

    mock_get_attachments.assert_not_called()
    assert "live-file.pdf" not in str(page)


def test_notification_status_page_template_attach_personalisation_wins_over_live_api_when_just_sent(
    client_request,
    mocker,
    service_one,
    fake_uuid,
    app_,
):
    # template_attach entries in personalisation should take priority over the
    # live template attachments API, just as "attach" entries do.
    notification = create_notification(
        template_type="email",
        personalisation={
            "_file_0": {
                "document": {
                    "sending_method": "template_attach",
                    "filename": "personalisation-file.pdf",
                    "file_size": 694807,
                    "url": "https://example.com/personalisation-file.pdf",
                }
            }
        },
    )

    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=notification,
    )
    mock_live_api = mocker.patch(
        "app.models.service.Service.get_template_attachments",
        return_value=[{"name": "live-file.pdf", "file_size": 694807, "status": "uploaded"}],
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [service_one["id"]]):
        page = client_request.get(
            "main.view_notification",
            service_id=service_one["id"],
            notification_id=fake_uuid,
            just_sent=True,
        )

    mock_live_api.assert_not_called()
    assert "personalisation-file.pdf — 694.8 kB" in str(page)
    assert "live-file.pdf" not in str(page)


def test_notification_status_page_shows_template_attach_for_any_service(
    client_request,
    mocker,
    service_one,
    fake_uuid,
    app_,
):
    notification = create_notification(
        template_type="email",
        personalisation={
            "_file_0": {
                "document": {
                    "sending_method": "template_attach",
                    "filename": "flagged-file.pdf",
                    "file_size": 694807,
                }
            }
        },
    )
    mocker.patch("app.notification_api_client.get_notification", return_value=notification)

    page = client_request.get(
        "main.view_notification",
        service_id=service_one["id"],
        notification_id=fake_uuid,
    )

    assert "Attachments" in [h2.text for h2 in page.select("h2")]
    assert "flagged-file.pdf" in str(page)


def test_notification_status_page_does_not_call_live_api_for_any_service(
    client_request,
    mocker,
    service_one,
    fake_uuid,
    app_,
):
    notification = create_notification(template_type="email", personalisation={"name": "Jo"})
    mocker.patch("app.notification_api_client.get_notification", return_value=notification)
    mock_live_api = mocker.patch(
        "app.models.service.Service.get_template_attachments",
        return_value=[{"name": "live-file.pdf", "file_size": 694807, "status": "uploaded"}],
    )

    page = client_request.get(
        "main.view_notification",
        service_id=service_one["id"],
        notification_id=fake_uuid,
        just_sent=True,
    )

    mock_live_api.assert_not_called()
    assert "live-file.pdf" not in str(page)


@pytest.mark.parametrize("message_type, has_problem_address_filter", [("sms", False), ("email", True)])
def test_problem_email_address_filter_only_present_when_viewing_emails(
    client_request,
    message_type,
    mock_get_notifications,
    mock_get_service_statistics,
    mock_get_service_data_retention,
    mock_has_no_jobs,
    mock_get_reports,
    has_problem_address_filter,
):
    client_request.login(create_active_user_with_permissions())
    page = client_request.get(
        "main.view_notifications",
        service_id=SERVICE_ONE_ID,
        message_type=message_type,
        status="sending,delivered,failed",
    )
    problem_address_filter = page.select_one(".multiple-choice > #pe_filter")

    assert (problem_address_filter is not None) == has_problem_address_filter


@pytest.mark.parametrize(
    "extra_args, expected_back_link",
    [
        (
            {},
            partial(
                url_for,
                "main.view_notifications",
                message_type="sms",
                status="sending,delivered,failed",
            ),
        ),
        (
            {"from_job": "job_id"},
            partial(url_for, "main.view_job", job_id="job_id"),
        ),
        (
            {"help": "0"},
            None,
        ),
        (
            {"help": "1"},
            None,
        ),
        (
            {"help": "2"},
            None,
        ),
    ],
)
def test_notification_status_shows_expected_back_link(
    client_request,
    mocker,
    mock_get_notification,
    fake_uuid,
    extra_args,
    expected_back_link,
):
    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
        **extra_args,
    )
    back_link = page.select_one(".back-link")

    if expected_back_link:
        assert back_link["href"] == expected_back_link(service_id=SERVICE_ONE_ID)
    else:
        assert back_link is None


@freeze_time("2012-01-01 01:01")
def test_notification_page_doesnt_link_to_template_in_tour(
    client_request,
    fake_uuid,
    mock_get_notification,
):
    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
        help=3,
    )

    assert normalize_spaces(page.select("main p:nth-of-type(1)")[0].text) == (
        "‘sample template’ was sent by Test User on 2012-01-01T01:01:00+00:00"
    )
    assert len(page.select("main p:nth-of-type(1) a")) == 0


@freeze_time("2016-01-01 01:01")
@pytest.mark.skip(reason="feature not in use")
def test_notification_page_shows_page_for_letter_notification(
    client_request,
    mocker,
    fake_uuid,
):
    count_of_pages = 3

    notification = mock_get_notification(
        mocker,
        fake_uuid,
        notification_status="created",
        template_type="letter",
        postage="second",
    )
    notification.created_at = datetime.utcnow()

    mock_page_count = mocker.patch(
        "app.main.views.notifications.get_page_count_for_letter",
        return_value=count_of_pages,
    )

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert normalize_spaces(page.select("main p:nth-of-type(1)")[0].text) == (
        "‘sample template’ was sent by Test User on 1 January at 1:01am"
    )
    assert normalize_spaces(page.select("main p:nth-of-type(2)")[0].text) == ("Printing starts today at 5:30pm")
    assert normalize_spaces(page.select("main p:nth-of-type(3)")[0].text) == ("Estimated delivery date: 6 January")
    assert len(page.select(".letter-postage")) == 1
    assert normalize_spaces(page.select_one(".letter-postage").text) == ("Postage: second class")
    assert page.select_one(".letter-postage")["class"] == [
        "letter-postage",
        "letter-postage-second",
    ]
    assert page.select("p.notification-status") == []

    letter_images = page.select("main img")

    assert len(letter_images) == count_of_pages

    for index in range(1, count_of_pages + 1):
        assert page.select("img")[index]["src"].endswith(".png?page={}".format(index))

    assert len(mock_page_count.call_args_list) == 1
    assert mock_page_count.call_args_list[0][0][0]["name"] == "sample template"
    assert mock_page_count.call_args_list[0][1]["values"] == {"name": "Jo"}


@freeze_time("2016-01-01 01:01")
@pytest.mark.parametrize(
    "is_precompiled_letter, expected_p1, expected_p2, expected_postage",
    (
        (
            True,
            "Provided as PDF on 1 January at 1:01am",
            "This letter passed our checks, but we will not print it because you used a test key.",
            "Postage: second class",
        ),
        (
            False,
            "‘sample template’ was sent on 1 January at 1:01am",
            "We will not print this letter because you used a test key.",
            "Postage: second class",
        ),
    ),
)
@pytest.mark.skip(reason="feature not in use")
def test_notification_page_shows_page_for_letter_sent_with_test_key(
    client_request,
    mocker,
    fake_uuid,
    is_precompiled_letter,
    expected_p1,
    expected_p2,
    expected_postage,
):
    mocker.patch(
        "app.main.views.notifications.view_letter_notification_as_preview",
        return_value=b"foo",
    )

    mocker.patch("app.main.views.notifications.pdf_page_count", return_value=1)

    mocker.patch(
        "app.main.views.notifications.get_page_count_for_letter",
        return_value=1,
    )

    notification = mock_get_notification(
        mocker,
        fake_uuid,
        notification_status="created",
        template_type="letter",
        is_precompiled_letter=is_precompiled_letter,
        postage="second",
        key_type="test",
        sent_one_off=False,
    )
    notification.created_at = datetime.utcnow()

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert normalize_spaces(page.select("main p:nth-of-type(1)")[0].text) == (expected_p1)
    assert normalize_spaces(page.select("main p:nth-of-type(2)")[0].text) == (expected_p2)
    assert normalize_spaces(page.select_one(".letter-postage").text) == expected_postage
    assert page.select("p.notification-status") == []


@pytest.mark.parametrize(
    "notification_status, expected_message",
    (
        (
            "permanent-failure",
            "Cancelled 1 January at 1:02am",
        ),
        (
            "cancelled",
            "Cancelled 1 January at 1:02am",
        ),
        (
            "validation-failed",
            "Validation failed – content is outside the printable area",
        ),
        (
            "technical-failure",
            "Technical failure – GC Notify will re-send once the team has fixed the problem",
        ),
    ),
)
@freeze_time("2016-01-01 01:01")
@pytest.mark.skip(reason="feature not in use")
def test_notification_page_shows_cancelled_or_failed_letter(
    client_request,
    mocker,
    fake_uuid,
    notification_status,
    expected_message,
):
    mock_get_notification(
        mocker,
        fake_uuid,
        template_type="letter",
        notification_status=notification_status,
    )
    mocker.patch("app.main.views.notifications.get_page_count_for_letter", return_value=1)

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert normalize_spaces(page.select("main p")[0].text) == ("‘sample template’ was sent by Test User on 1 January at 1:01am")
    assert normalize_spaces(page.select("main p")[1].text) == (expected_message)
    assert not page.select("p.notification-status")

    assert page.select_one("main img")["src"].endswith(".png?page=1")


@pytest.mark.parametrize("notification_type", ["email", "sms"])
@freeze_time("2016-01-01 15:00")
def test_notification_page_does_not_show_cancel_link_for_sms_or_email_notifications(
    client_request, mocker, fake_uuid, notification_type, mock_get_notification
):
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(
            template_type=notification_type,
            notification_status="created",
        ),
    )

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert "Cancel sending this letter" not in normalize_spaces(page.text)


@freeze_time("2016-01-01 15:00")
def test_notification_page_shows_cancel_link_for_letter_which_can_be_cancelled(
    client_request,
    mocker,
    fake_uuid,
):
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(
            template_type="letter",
            notification_status="created",
        ),
    )
    mocker.patch("app.main.views.notifications.get_page_count_for_letter", return_value=1)

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert "Cancel sending this letter" in normalize_spaces(page.text)


@freeze_time("2016-01-01 15:00")
def test_notification_page_does_not_show_cancel_link_for_letter_which_cannot_be_cancelled(
    client_request,
    mocker,
    fake_uuid,
):
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(
            template_type="letter",
            notification_status="delivered",
        ),
    )
    mocker.patch("app.main.views.notifications.get_page_count_for_letter", return_value=1)

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert "Cancel sending this letter" not in normalize_spaces(page.text)


@freeze_time("2016-01-01 18:00")
@pytest.mark.skip(reason="feature not in use")
def test_notification_page_shows_page_for_first_class_letter_notification(
    client_request,
    mocker,
    fake_uuid,
):
    mock_get_notification(
        mocker,
        fake_uuid,
        notification_status="pending-virus-check",
        template_type="letter",
        postage="first",
    )
    mocker.patch("app.main.views.notifications.get_page_count_for_letter", return_value=3)

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert normalize_spaces(page.select("main p:nth-of-type(2)")[0].text) == "Printing starts tomorrow at 5:30pm"
    assert normalize_spaces(page.select("main p:nth-of-type(3)")[0].text) == "Estimated delivery date: 5 January"
    assert normalize_spaces(page.select_one(".letter-postage").text) == ("Postage: first class")
    assert page.select_one(".letter-postage")["class"] == [
        "letter-postage",
        "letter-postage-first",
    ]


@pytest.mark.parametrize("filetype", ["pdf", "png"])
def test_should_show_image_of_letter_notification(
    logged_in_client,
    fake_uuid,
    mocker,
    filetype,
):
    mocker.patch("app.notification_api_client.get_notification", return_value=create_notification(template_type="letter"))

    mocker.patch(
        "app.main.views.notifications.notification_api_client.get_notification_letter_preview",
        return_value={"content": base64.b64encode(b"foo").decode("utf-8")},
    )

    response = logged_in_client.get(
        url_for(
            "main.view_letter_notification_as_preview",
            service_id=SERVICE_ONE_ID,
            notification_id=fake_uuid,
            filetype=filetype,
        )
    )

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "foo"


def test_should_show_image_of_letter_notification_that_failed_validation(logged_in_client, fake_uuid, mocker):
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(
            template_type="letter",
            notification_status="validation-failed",
        ),
    )

    mocker.patch(
        "app.main.views.notifications.notification_api_client.get_notification_letter_preview_with_overlay",
        return_value={"content": base64.b64encode(b"foo").decode("utf-8")},
    )

    response = logged_in_client.get(
        url_for(
            "main.view_letter_notification_as_preview",
            service_id=SERVICE_ONE_ID,
            notification_id=fake_uuid,
            filetype="png",
        )
    )

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "foo"


def test_should_show_preview_error_image_letter_notification_on_preview_error(
    logged_in_client,
    fake_uuid,
    mocker,
):
    mocker.patch("app.notification_api_client.get_notification", return_value=create_notification(template_type="letter"))

    mocker.patch(
        "app.main.views.notifications.notification_api_client.get_notification_letter_preview",
        side_effect=APIError,
    )

    mocker.patch("builtins.open", mock_open(read_data="preview error image"))

    response = logged_in_client.get(
        url_for(
            "main.view_letter_notification_as_preview",
            service_id=SERVICE_ONE_ID,
            notification_id=fake_uuid,
            filetype="png",
        )
    )

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "preview error image"


def test_notifification_page_shows_error_message_if_precompiled_letter_cannot_be_opened(
    client_request,
    mocker,
    fake_uuid,
):
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(
            notification_status="validation-failed",
            template_type="letter",
            is_precompiled_letter=True,
        ),
    )
    mocker.patch(
        "app.main.views.notifications.view_letter_notification_as_preview",
        side_effect=PdfReadError(),
    )
    mocker.patch("app.main.views.notifications.pdf_page_count", side_effect=PdfReadError())
    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    error_message = page.find("p", class_="notification-status-cancelled").text
    assert normalize_spaces(error_message) == "Validation failed – this isn’t a PDF file that Notification can read"


def test_should_404_for_unknown_extension(
    client_request,
    fake_uuid,
):
    client_request.get(
        "main.view_letter_notification_as_preview",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
        filetype="docx",
        _expected_status=404,
    )


@pytest.mark.parametrize(
    "template_type, expected_link",
    [
        ("email", lambda notification_id: None),
        ("sms", lambda notification_id: None),
        (
            "letter",
            partial(
                url_for,
                "main.view_letter_notification_as_preview",
                service_id=SERVICE_ONE_ID,
                filetype="pdf",
            ),
        ),
    ],
)
def test_notification_page_has_link_to_download_letter(
    client_request,
    mocker,
    fake_uuid,
    service_one,
    template_type,
    expected_link,
):
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(notification_status="created", template_type=template_type),
    )
    mocker.patch("app.main.views.notifications.get_page_count_for_letter", return_value=1)

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    try:
        download_link = page.select_one("a[download]")["href"]
    except TypeError:
        download_link = None

    assert download_link == expected_link(notification_id=fake_uuid)


@pytest.mark.parametrize(
    "is_precompiled_letter, has_template_link",
    [
        (True, False),
        (False, True),
    ],
)
def test_notification_page_has_expected_template_link_for_letter(
    client_request,
    mocker,
    fake_uuid,
    service_one,
    is_precompiled_letter,
    has_template_link,
):
    mocker.patch(
        "app.main.views.notifications.view_letter_notification_as_preview",
        return_value=b"foo",
    )

    mocker.patch("app.main.views.notifications.pdf_page_count", return_value=1)
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(
            template_type="letter",
            is_precompiled_letter=is_precompiled_letter,
        ),
    )

    mocker.patch("app.main.views.notifications.get_page_count_for_letter", return_value=1)

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    link = page.select_one("main > div > p:nth-of-type(1) > a")

    if has_template_link:
        assert link
    else:
        assert link is None


@pytest.mark.skip(reason="feature not in use")
def test_should_show_image_of_precompiled_letter_notification(
    logged_in_client,
    fake_uuid,
    mocker,
):
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(template_type="letter", is_precompiled_letter=True),
    )

    mock_pdf_page_count = mocker.patch("app.main.views.notifications.pdf_page_count", return_value=1)

    mocker.patch(
        "app.main.views.notifications.notification_api_client.get_notification_letter_preview",
        return_value={"content": base64.b64encode(b"foo").decode("utf-8")},
    )

    response = logged_in_client.get(
        url_for(
            "main.view_letter_notification_as_preview",
            service_id=SERVICE_ONE_ID,
            notification_id=fake_uuid,
            filetype="png",
        )
    )

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "foo"
    assert mock_pdf_page_count.called_once()


@freeze_time("2016-01-01 15:00")
def test_show_cancel_letter_confirmation(
    client_request,
    mocker,
    fake_uuid,
):
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(
            template_type="letter",
            notification_status="created",
        ),
    )
    mocker.patch("app.main.views.notifications.get_page_count_for_letter", return_value=1)

    page = client_request.get(
        "main.cancel_letter",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    flash_message = normalize_spaces(page.find("div", class_="banner-dangerous").text)

    assert "Are you sure you want to cancel sending this letter?" in flash_message


@freeze_time("2016-01-01 15:00")
def test_cancelling_a_letter_calls_the_api(
    client_request,
    mocker,
    fake_uuid,
):
    mocker.patch(
        "app.notification_api_client.get_notification",
        return_value=create_notification(
            template_type="letter",
            notification_status="created",
        ),
    )
    mocker.patch("app.main.views.notifications.get_page_count_for_letter", return_value=1)
    cancel_endpoint = mocker.patch("app.main.views.notifications.notification_api_client.update_notification_to_cancelled")

    client_request.post(
        "main.cancel_letter",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
        _follow_redirects=True,
        _expected_redirect=None,
    )

    assert cancel_endpoint.called


def _scheduled_notification(template_type, scheduled_for="2099-01-22T20:52:00.000000+00:00"):
    notification = create_notification(template_type=template_type, notification_status="created")
    notification["scheduled_for"] = scheduled_for
    return notification


@pytest.mark.parametrize(
    "template_type, expected_title, expected_button",
    [
        ("email", "Scheduled email", "Cancel scheduled email"),
        ("sms", "Scheduled text message", "Cancel scheduled text message"),
    ],
)
def test_notification_page_shows_scheduled_notification(
    client_request,
    mocker,
    fake_uuid,
    template_type,
    expected_title,
    expected_button,
):
    mocker.patch("app.notification_api_client.get_notification", return_value=_scheduled_notification(template_type))

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert normalize_spaces(page.select_one("h1").text) == expected_title
    assert (
        normalize_spaces(page.select("main p:nth-of-type(1)")[0].text)
        == "‘sample template’ is scheduled for 2099-01-22T20:52:00.000000+00:00 by Test User"
    )
    assert normalize_spaces(page.select_one(".notification-status").text) == ("Scheduled for 2099-01-22T20:52:00.000000+00:00")
    assert page.select_one(".notification-status time.local-datetime-short")

    form = page.select_one("form[action$='/cancel-scheduled']")
    assert form["action"] == url_for("main.cancel_scheduled_notification", service_id=SERVICE_ONE_ID, notification_id=fake_uuid)
    assert normalize_spaces(form.select_one("button").text) == expected_button
    assert page.select_one(".back-link")["href"] == url_for("main.service_dashboard", service_id=SERVICE_ONE_ID)


def test_notification_page_hides_scheduled_by_when_just_sent(
    client_request,
    mocker,
    fake_uuid,
):
    mocker.patch("app.notification_api_client.get_notification", return_value=_scheduled_notification("email"))

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
        just_sent=True,
    )

    assert (
        normalize_spaces(page.select("main p:nth-of-type(1)")[0].text)
        == "‘sample template’ is scheduled for 2099-01-22T20:52:00.000000+00:00"
    )


def test_notification_page_shows_api_key_that_scheduled_notification(
    client_request,
    mocker,
    fake_uuid,
):
    notification = _scheduled_notification("email")
    notification["created_by"] = None
    notification["key_name"] = "my key"
    mocker.patch("app.notification_api_client.get_notification", return_value=notification)

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert (
        normalize_spaces(page.select("main p:nth-of-type(1)")[0].text)
        == "‘sample template’ is scheduled for 2099-01-22T20:52:00.000000+00:00 by API key ‘my key’"
    )


def test_notification_page_hides_cancel_scheduled_button_without_send_messages_permission(
    client_request,
    mocker,
    fake_uuid,
    active_user_view_permissions,
):
    client_request.login(active_user_view_permissions)
    mocker.patch("app.notification_api_client.get_notification", return_value=_scheduled_notification("email"))

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert "Scheduled for" in normalize_spaces(page.select_one(".notification-status").text)
    assert not page.select("form[action$='/cancel-scheduled']")


def test_notification_page_does_not_show_scheduled_ui_for_sent_notifications(
    client_request,
    mocker,
    fake_uuid,
):
    notification = create_notification(template_type="email", notification_status="sending")
    notification["scheduled_for"] = None
    mocker.patch("app.notification_api_client.get_notification", return_value=notification)

    page = client_request.get(
        "main.view_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
    )

    assert normalize_spaces(page.select_one("h1").text) == "Email sent"
    assert normalize_spaces(page.select_one(".notification-status").text) == "In transit"
    assert not page.select("form[action$='/cancel-scheduled']")


def test_cancel_scheduled_notification_redirects_to_dashboard(
    client_request,
    mocker,
    fake_uuid,
):
    mock_cancel = mocker.patch("app.notification_api_client.cancel_scheduled_notification")

    client_request.post(
        "main.cancel_scheduled_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
        _expected_redirect=url_for("main.service_dashboard", service_id=SERVICE_ONE_ID),
    )

    mock_cancel.assert_called_once_with(SERVICE_ONE_ID, fake_uuid)
    with client_request.session_transaction() as session:
        assert session["_flashes"] == [("default_with_tick", "Scheduled message cancelled")]


def test_cancel_scheduled_notification_shows_error_if_already_sent(
    client_request,
    mocker,
    fake_uuid,
):
    mocker.patch(
        "app.notification_api_client.cancel_scheduled_notification",
        side_effect=HTTPError(response=mocker.Mock(status_code=400, json=dict), message="already sent"),
    )

    client_request.post(
        "main.cancel_scheduled_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
        _expected_redirect=url_for("main.view_notification", service_id=SERVICE_ONE_ID, notification_id=fake_uuid),
    )

    with client_request.session_transaction() as session:
        assert session["_flashes"] == [("error", "This message has already been sent and can no longer be cancelled.")]


def test_cancel_scheduled_notification_requires_send_messages_permission(
    client_request,
    mocker,
    fake_uuid,
    active_user_view_permissions,
):
    client_request.login(active_user_view_permissions)
    mock_cancel = mocker.patch("app.notification_api_client.cancel_scheduled_notification")

    client_request.post(
        "main.cancel_scheduled_notification",
        service_id=SERVICE_ONE_ID,
        notification_id=fake_uuid,
        _expected_status=403,
    )

    mock_cancel.assert_not_called()
