import io
import json
from datetime import datetime
from functools import partial
from unittest.mock import ANY, MagicMock, Mock, patch
from uuid import UUID

import pytest
from app.main.forms import TC_PRIORITY_VALUE
from app.main.views.templates import (
    delete_preview_data,
    get_human_readable_delta,
    get_preview_data,
    set_preview_data,
)
from app.models.enum.template_process_types import TemplateProcessTypes
from app.models.service import Service
from app.sample_template_utils import clear_sample_template_cache
from flask import url_for
from flask_login import current_user
from freezegun import freeze_time
from notifications_python_client.errors import HTTPError
from notifications_utils.email_assets import email_asset_urls

from tests import (
    TESTING_TEMPLATE_CATEGORY,
    MockRedis,
    sample_uuid,
    single_notification_json,
    template_json,
    validate_route_permission,
)
from tests.app.main.views.test_template_folders import (
    CHILD_FOLDER_ID,
    FOLDER_TWO_ID,
    PARENT_FOLDER_ID,
    _folder,
    _template,
)
from tests.conftest import (
    DEFAULT_TEMPLATE_CATEGORY_LOW,
    SERVICE_ONE_ID,
    SERVICE_TWO_ID,
    TEMPLATE_ONE_ID,
    ClientRequest,
    ElementNotFound,
    create_active_caseworking_user,
    create_active_user_view_permissions,
    create_email_branding,
    create_email_brandings,
    create_email_template,
    create_letter_contact_block,
    create_letter_template,
    create_letter_template_with_variables,
    create_sms_template,
    create_template,
    fake_uuid,
    mock_get_service_template_with_process_type,
    normalize_spaces,
    set_config,
)

DEFAULT_PROCESS_TYPE = TemplateProcessTypes.BULK.value


@pytest.mark.parametrize("header_type, branding_id", [("gc_fr", None), ("custom", "1")])
def test_email_content_editor_does_not_show_branding_controls(
    app_, client_request, service_one, mock_get_template_categories, mock_get_all_email_branding, header_type, branding_id
):
    service_one["organisation"] = "organisation-id"
    service_one.update(default_header_type=header_type, default_header_email_branding_id=branding_id)
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get(".add_service_template", service_id=SERVICE_ONE_ID, template_type="email")

    assert not page.select('[name="header"], [name="email_header"], [name="footer_type"]')


@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize("from_sample", [False, True])
def test_create_email_template_saves_branding_through_preview(
    app_,
    client_request,
    mock_get_template_categories,
    mock_get_all_email_branding,
    mock_create_service_template,
    mocker,
    preview,
    from_sample,
    sample_email_id,
    mock_create_temporary_sample_template,
    service_one,
):
    service_one.update(default_header_type="gc_fr", default_header_email_branding_id=None)
    preview_store = mocker.patch("app.main.views.templates.set_preview_data")
    route_args = {"service_id": SERVICE_ONE_ID, "template_type": "email"}
    if from_sample:
        route_args["template_id"] = sample_email_id
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        client_request.post(
            ".create_from_sample_template" if from_sample else ".add_service_template",
            **route_args,
            _data={
                "name": "New email",
                "subject": "Subject",
                "template_content": "Body",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "process_type": TC_PRIORITY_VALUE,
                "button_pressed": "preview" if preview else "save",
            },
        )
        if preview:
            saved = preview_store.call_args.args[0]
            assert saved["header_type"] == "gc_fr"
            mocker.patch("app.main.views.templates.get_preview_data", return_value=saved)
            preview_args = {"sample_template_id": sample_email_id} if from_sample else {}
            client_request.post(
                ".preview_template_sample" if from_sample else ".preview_template",
                service_id=SERVICE_ONE_ID,
                _data={"button_pressed": "save"},
                **preview_args,
            )
    payload = mock_create_service_template.call_args.kwargs
    assert payload["header_type"] == "gc_fr"
    assert payload["header_email_branding_id"] is None
    assert payload["footer_type"] == "wordmark"


@pytest.mark.parametrize("preview", [False, True])
def test_create_email_template_defaults_to_no_branding_without_footer(
    app_,
    client_request,
    mock_get_template_categories,
    mock_create_service_template,
    mocker,
    preview,
    service_one,
):
    service_one.update(default_header_type="custom", default_header_email_branding_id="no-branding-id")
    mocker.patch(
        "app.email_branding.email_branding_client.get_email_branding",
        return_value=create_email_branding(
            "no-branding-id",
            {"brand_type": "no_branding", "name": "no branding", "logo": None, "text": None},
        ),
    )
    preview_store = mocker.patch("app.main.views.templates.set_preview_data")
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="email",
            _data={
                "name": "New email",
                "subject": "Subject",
                "template_content": "Body",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "process_type": TC_PRIORITY_VALUE,
                "button_pressed": "preview" if preview else "save",
            },
        )
        if preview:
            saved = preview_store.call_args.args[0]
            assert saved["header_type"] == "none"
            assert saved["header_email_branding_id"] is None
            assert saved["footer_type"] == "none"
            mocker.patch("app.main.views.templates.get_preview_data", return_value=saved)
            client_request.post(".preview_template", service_id=SERVICE_ONE_ID, _data={"button_pressed": "save"})

    payload = mock_create_service_template.call_args.kwargs
    assert payload["header_type"] == "none"
    assert payload["header_email_branding_id"] is None
    assert payload["footer_type"] == "none"


@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize("header, footer", [("gc_fr", "none"), ("none", "wordmark"), ("1", "none")])
def test_edit_email_template_preserves_branding(
    app_,
    client_request,
    service_one,
    mock_get_service_email_template,
    mock_update_service_template,
    mock_get_template_categories,
    mock_get_all_email_branding,
    mock_get_email_branding,
    fake_uuid,
    header,
    footer,
    mocker,
    preview,
):
    service_one["organisation"] = "organisation-id"
    response = mock_get_service_email_template.side_effect(SERVICE_ONE_ID, fake_uuid)
    response["data"].update(
        header_type="custom" if header == "1" else header,
        header_email_branding_id="1" if header == "1" else None,
        footer_type=footer,
    )
    mock_get_service_email_template.side_effect = None
    mock_get_service_email_template.return_value = response
    preview_store = mocker.patch("app.main.views.templates.set_preview_data")
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        client_request.post(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _data={
                "name": "Email",
                "subject": "Subject",
                "template_content": "Body",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "process_type": DEFAULT_PROCESS_TYPE,
                "button_pressed": "preview" if preview else "save",
            },
        )
        if preview:
            saved = preview_store.call_args.args[0]
            mocker.patch("app.main.views.templates.get_preview_data", return_value=saved)
            page = client_request.get(".edit_service_template", service_id=SERVICE_ONE_ID, template_id=fake_uuid)
            assert not page.select('[name="header"], [name="email_header"], [name="footer_type"]')
            assert saved["header_type"] == ("custom" if header == "1" else header)
            assert saved["footer_type"] == footer
            client_request.post(
                ".preview_template", service_id=SERVICE_ONE_ID, template_id=fake_uuid, _data={"button_pressed": "save"}
            )

    payload = mock_update_service_template.call_args.kwargs
    if preview:
        assert payload["header_type"] == ("custom" if header == "1" else header)
        assert payload["header_email_branding_id"] == ("1" if header == "1" else None)
        assert payload["footer_type"] == footer
    else:
        assert not {"header_type", "header_email_branding_id", "footer_type"} & payload.keys()


def test_edit_template_preserves_assigned_legacy_header(
    app_,
    client_request,
    mock_get_service_email_template,
    mock_get_template_categories,
    mock_get_all_email_branding,
    mock_get_email_branding,
    fake_uuid,
):
    response = mock_get_service_email_template.side_effect(SERVICE_ONE_ID, fake_uuid)
    response["data"].update(header_type="custom", header_email_branding_id="legacy-logo", footer_type="none")
    mock_get_service_email_template.side_effect = None
    mock_get_service_email_template.return_value = response
    mock_get_email_branding.side_effect = None
    mock_get_email_branding.return_value = create_email_branding("legacy-logo")

    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get(".edit_template_branding", service_id=SERVICE_ONE_ID, template_id=fake_uuid)
    assert page.select_one('select[name="header"] option:checked')["value"] == "legacy-logo"
    assert page.select_one('input[name="footer_type"][checked]')["value"] == "none"


@pytest.mark.parametrize("header, footer", [("unavailable-logo", "wordmark"), ("gc_en", "invalid"), ("", "wordmark")])
def test_template_branding_rejects_invalid_selections(
    app_, client_request, mock_get_service_email_template, mocker, header, footer
):
    update = mocker.patch("app.service_api_client.update_service_template_branding")
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        client_request.post(
            ".edit_template_branding",
            service_id=SERVICE_ONE_ID,
            template_id=TEMPLATE_ONE_ID,
            _data={"header": header, "footer_type": footer},
            _expected_status=200,
        )
    update.assert_not_called()


def test_copy_email_template_uses_destination_branding(
    app_,
    client_request,
    service_one,
    active_user_with_permission_to_two_services,
    mock_get_service_templates,
    mock_get_service_email_template,
    mock_get_template_categories,
    mock_get_non_empty_organisations_and_services_for_user,
    mock_create_service_template,
):
    service_one.update(default_header_type="gc_fr", default_header_email_branding_id=None)
    response = mock_get_service_email_template.side_effect(SERVICE_TWO_ID, TEMPLATE_ONE_ID)
    response["data"].update(header_type="custom", header_email_branding_id="source-only-logo", footer_type="none")
    mock_get_service_email_template.side_effect = None
    mock_get_service_email_template.return_value = response
    client_request.login(active_user_with_permission_to_two_services)
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get(
            ".copy_template", service_id=SERVICE_ONE_ID, template_id=TEMPLATE_ONE_ID, from_service=SERVICE_TWO_ID
        )
        assert not page.select('[name="header"], [name="email_header"], [name="footer_type"]')
        client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="email",
            _data={
                "name": "Copied email",
                "subject": "Subject",
                "template_content": "Body",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "process_type": TC_PRIORITY_VALUE,
            },
        )
    payload = mock_create_service_template.call_args.kwargs
    assert payload["header_type"] == "gc_fr"
    assert payload["header_email_branding_id"] is None
    assert payload["footer_type"] == "wordmark"


@pytest.mark.parametrize("header", ["gc_en", "gc_fr", "none", "1"])
@pytest.mark.parametrize("footer", ["wordmark", "none"])
def test_template_branding_editor_saves_selections(
    app_, client_request, service_one, mock_get_service_email_template, mock_get_all_email_branding, mocker, header, footer
):
    service_one["organisation"] = "organisation-id"
    update = mocker.patch("app.service_api_client.update_service_template_branding")
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        client_request.post(
            ".edit_template_branding",
            service_id=SERVICE_ONE_ID,
            template_id=TEMPLATE_ONE_ID,
            _data={"header": header, "footer_type": footer},
            _expected_redirect=url_for(".view_template", service_id=SERVICE_ONE_ID, template_id=TEMPLATE_ONE_ID),
        )
    update.assert_called_once_with(
        SERVICE_ONE_ID,
        TEMPLATE_ONE_ID,
        header_type="custom" if header == "1" else header,
        header_email_branding_id="1" if header == "1" else None,
        footer_type=footer,
    )


@pytest.mark.parametrize("header_type, branding_id", [("gc_fr", None), ("custom", "1"), ("none", None), (None, None)])
def test_template_branding_editor_shows_saved_selections(
    app_, client_request, mock_get_service_email_template, mock_get_email_branding, fake_uuid, header_type, branding_id
):
    response = mock_get_service_email_template.side_effect(SERVICE_ONE_ID, fake_uuid)
    response["data"].update(header_type=header_type, header_email_branding_id=branding_id, footer_type="none")
    mock_get_service_email_template.side_effect = None
    mock_get_service_email_template.return_value = response
    mock_get_email_branding.side_effect = None
    mock_get_email_branding.return_value = create_email_branding(branding_id)

    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get(".edit_template_branding", service_id=SERVICE_ONE_ID, template_id=fake_uuid)

    selected_header = branding_id or header_type or "gc_en"
    assert page.select_one('select[name="header"] option[selected]')["value"] == selected_header
    assert page.select_one('input[name="footer_type"][checked]')["value"] == "none"
    shown_header = [p for p in page.select("[data-header-preview]") if not p.has_attr("hidden")]
    shown_footer = [p for p in page.select("[data-footer-preview]") if not p.has_attr("hidden")]
    assert [preview["data-header-preview"] for preview in shown_header] == [selected_header]
    assert [preview["data-footer-preview"] for preview in shown_footer] == ["none"]
    assert not page.select("[data-header-preview] .cursor-pointer")
    assert not page.select("[data-header-preview] .transition-all")
    service_header_link = page.select_one(f'a[href="/services/{SERVICE_ONE_ID}/header"]')
    assert service_header_link.get_text(strip=True) == "Change headers for service"
    assert page.select_one(".page-footer button").get_text(strip=True) == "Save"
    assert "Email subject" not in page.text
    assert "Your message content will appear here." not in page.text
    assert "The Federal Identity Program (FIP)" in page.text


@pytest.mark.parametrize("logos", [2, 4])
def test_template_branding_editor_uses_select_for_headers(
    app_, client_request, service_one, mock_get_service_email_template, mocker, logos
):
    service_one["organisation"] = "organisation-id"
    mocker.patch(
        "app.notify_client.email_branding_client.email_branding_client.get_all_email_branding",
        return_value=create_email_brandings(logos),
    )
    mocker.patch(
        "app.notify_client.email_branding_client.email_branding_client.get_email_branding",
        return_value=create_email_branding("1"),
    )
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get(".edit_template_branding", service_id=SERVICE_ONE_ID, template_id=TEMPLATE_ONE_ID)
    assert page.select('select[name="header"]')
    assert not page.select('input[name="header"]')


@pytest.mark.parametrize("template_type, archived", [("sms", False), ("email", True)])
def test_template_branding_editor_is_unavailable_for_template_type_or_archive(
    app_, client_request, mock_get_service_email_template, template_type, archived
):
    response = mock_get_service_email_template.side_effect(SERVICE_ONE_ID, TEMPLATE_ONE_ID)
    response["data"].update(template_type=template_type, archived=archived)
    mock_get_service_email_template.side_effect = None
    mock_get_service_email_template.return_value = response
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        client_request.get(
            ".edit_template_branding",
            service_id=SERVICE_ONE_ID,
            template_id=TEMPLATE_ONE_ID,
            _expected_status=404,
            _test_page_title=False,
        )


# TODO: Remove this test when FF_TEMPLATE_EMAIL_BRANDING is removed
def test_template_branding_editor_is_unavailable_when_flag_disabled_REMOVE_FF(
    app_, client_request, mock_get_service_email_template
):
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", False):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        client_request.get(
            ".edit_template_branding",
            service_id=SERVICE_ONE_ID,
            template_id=TEMPLATE_ONE_ID,
            _expected_status=404,
            _test_page_title=False,
        )


# TODO: Remove this test when FF_TEMPLATE_EMAIL_BRANDING is removed
def test_template_branding_link_is_hidden_when_flag_disabled_REMOVE_FF(
    app_, client_request, mock_get_service_email_template, mock_get_limit_stats
):
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", False):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get(
            ".view_template", service_id=SERVICE_ONE_ID, template_id=TEMPLATE_ONE_ID, _test_page_title=False
        )

    assert not page.select_one('[data-testid="edit-template-branding"]')


def test_template_branding_link_is_below_email_preview(
    app_, client_request, mock_get_service_email_template, mock_get_limit_stats
):
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get(
            ".view_template", service_id=SERVICE_ONE_ID, template_id=TEMPLATE_ONE_ID, _test_page_title=False
        )

    link = page.select_one('[data-testid="edit-template-branding"]')
    assert link["href"] == url_for(".edit_template_branding", service_id=SERVICE_ONE_ID, template_id=TEMPLATE_ONE_ID)
    assert page.select_one(".email-message").find_next("a", attrs={"data-testid": "edit-template-branding"}) == link


@pytest.mark.parametrize("method", ["get", "post"])
def test_template_branding_requires_manage_templates(app_, client_request, mock_get_service_email_template, method):
    client_request.login(create_active_user_view_permissions())
    kwargs = {"_test_page_title": False} if method == "get" else {}
    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        getattr(client_request, method)(
            ".edit_template_branding",
            service_id=SERVICE_ONE_ID,
            template_id=TEMPLATE_ONE_ID,
            _expected_status=403,
            **kwargs,
        )


@pytest.fixture
def mock_notification_counts_client():
    with patch("app.main.views.templates.notification_counts_client") as mock:
        mock.get_limit_stats.return_value = {
            "email": {
                "annual": {"limit": 1000, "sent": 10, "remaining": 990},
                "daily": {"limit": 100, "sent": 5, "remaining": 95},
            },
            "sms": {
                "annual": {"limit": 1000, "sent": 10, "remaining": 990},
                "daily": {"limit": 100, "sent": 5, "remaining": 95},
            },
        }
        yield mock


class TestRedisPreviewUtilities:
    def test_set_get(self, fake_uuid, mocker):
        mock_redis_obj = MockRedis()
        mock_redis_method = MagicMock()
        mock_redis_method.get = Mock(side_effect=mock_redis_obj.get)
        mock_redis_method.set = Mock(side_effect=mock_redis_obj.set)
        mocker.patch("app.main.views.templates.redis_client", mock_redis_method)

        expected_data = {
            "name": "test name",
            "content": "test content",
            "template_content": "test content",
            "subject": "test subject",
            "template_type": "email",
            "process_type": DEFAULT_PROCESS_TYPE,
            "id": fake_uuid,
            "folder": None,
            "reply_to_text": "reply@go.com",
        }
        set_preview_data(expected_data, fake_uuid)
        actual_data = get_preview_data(fake_uuid)

        assert actual_data == expected_data

    def test_delete(self, fake_uuid, mocker):
        mock_redis_obj = MockRedis()
        mock_redis_method = MagicMock()
        mock_redis_method.get = Mock(side_effect=mock_redis_obj.get)
        mock_redis_method.set = Mock(side_effect=mock_redis_obj.set)
        mock_redis_method.delete = Mock(side_effect=mock_redis_obj.delete)
        mocker.patch("app.main.views.templates.redis_client", mock_redis_method)

        data = {
            "name": "test name",
            "content": "test content",
            "template_content": "test content",
            "subject": "test subject",
            "template_type": "email",
            "process_type": DEFAULT_PROCESS_TYPE,
            "id": fake_uuid,
            "folder": None,
            "reply_to_text": "reply@go.com",
        }
        set_preview_data(data, fake_uuid)
        delete_preview_data(fake_uuid)
        actual_data = get_preview_data(fake_uuid)

        assert actual_data == {}


class TestSendOtherCategoryInfo:
    def test_create_email_template_cat_other_to_freshdesk(
        self,
        client_request,
        mock_create_service_template,
        mock_get_template_folders,
        mock_get_service_template_when_no_template_exists,
        mock_get_template_categories,
        mock_send_other_category_to_freshdesk,
        mock_get_limit_stats,
        active_user_with_permissions,
        fake_uuid,
        app_,
    ):
        client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="email",
            _data={
                "name": "new name",
                "subject": "Food incoming!",
                "template_content": "here's a burrito 🌯",
                "template_type": "email",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "service": SERVICE_ONE_ID,
                "process_type": None,
                "button_pressed": "save",
                "template_category_other": "hello",
            },
            _follow_redirects=True,
        )
        assert mock_create_service_template.called is True
        assert mock_send_other_category_to_freshdesk.called is True
        mock_send_other_category_to_freshdesk.assert_called_once_with(
            active_user_with_permissions["id"], SERVICE_ONE_ID, "hello", None, fake_uuid
        )

    def test_edit_email_template_cat_other_to_freshdesk(
        self,
        mocker,
        client_request,
        mock_get_template_categories,
        mock_update_service_template,
        mock_send_other_category_to_freshdesk,
        mock_get_limit_stats,
        active_user_with_permissions,
        fake_uuid,
        app_,
    ):
        current_user.verified_phonenumber = True
        mock_get_service_template_with_process_type(mocker, "bulk", None)
        name = "new name"
        content = "template <em>content</em> with & entity"
        client_request.post(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _data={
                "id": fake_uuid,
                "name": name,
                "template_content": content,
                "template_type": "sms",
                "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
                "service": SERVICE_ONE_ID,
                "template_category_other": "hello",
                "reply_to_text": "reply@go.com",
                "process_type": None,
                "text_direction_rtl": None,
            },
            _follow_redirects=True,
        )

        mock_update_service_template.assert_called_with(
            fake_uuid,
            name,
            "sms",
            content,
            SERVICE_ONE_ID,
            None,
            None,
            DEFAULT_TEMPLATE_CATEGORY_LOW,
            False,
            use_custom_unsubscribe_url=None,
        )
        assert mock_send_other_category_to_freshdesk.called is True
        mock_send_other_category_to_freshdesk.assert_called_once_with(
            active_user_with_permissions["id"], SERVICE_ONE_ID, "hello", None, fake_uuid
        )


def test_should_show_empty_page_when_no_templates(
    client_request,
    service_one,
    mock_get_service_templates_when_no_templates_exist,
    mock_get_template_folders,
    app_,
):
    page = client_request.get(
        "main.choose_template",
        service_id=service_one["id"],
    )
    assert normalize_spaces(page.select_one("h1").text) == ("Your Templates")
    assert normalize_spaces(page.select_one("main p").text) == (
        "To send messages, create a template or work from an existing template. You can also create folders to organize your templates."
    )
    assert page.select_one("#add_new_folder_form")
    assert page.select_one("#add_new_template_form")


def test_should_show_create_template_button_if_service_has_folder_permission(
    client_request: ClientRequest,
    service_one: Service,
    mock_get_service_templates_when_no_templates_exist,
    mock_get_template_folders,
    app_,
):
    page = client_request.get(
        "main.choose_template",
        service_id=service_one.id,
    )
    assert normalize_spaces(page.select_one("h1").text) == ("Your Templates")
    assert normalize_spaces(page.select_one("main p").text) == (
        "To send messages, create a template or work from an existing template. You can also create folders to organize your templates."
    )
    assert "Create template" in page.select_one("#add_new_template_form a.button").text


@pytest.mark.parametrize(
    "user, expected_page_title, extra_args, expected_templates",
    [
        (
            create_active_user_view_permissions(),
            "Your Templates",
            {},
            [
                "sms_template_one",
                "sms_template_two",
                "email_template_one",
                "email_template_two",
                "letter_template_one",
                "letter_template_two",
            ],
        ),
        (
            create_active_user_view_permissions(),
            "Your Templates",
            {"template_type": "sms"},
            ["sms_template_one", "sms_template_two"],
        ),
        (
            create_active_user_view_permissions(),
            "Your Templates",
            {"template_type": "email"},
            ["email_template_one", "email_template_two"],
        ),
        (
            create_active_user_view_permissions(),
            "Your Templates",
            {"template_type": "letter"},
            ["letter_template_one", "letter_template_two"],
        ),
        (
            create_active_caseworking_user(),
            "Your Templates",
            {},
            [
                "sms_template_one",
                "sms_template_two",
                "email_template_one",
                "email_template_two",
                "letter_template_one",
                "letter_template_two",
            ],
        ),
        (
            create_active_caseworking_user(),
            "Your Templates",
            {"template_type": "email"},
            ["email_template_one", "email_template_two"],
        ),
    ],
)
def test_should_show_page_for_choosing_a_template(
    client_request,
    mock_get_service_templates,
    mock_get_template_folders,
    mock_has_no_jobs,
    extra_args,
    expected_templates,
    service_one,
    mocker,
    fake_uuid,
    user,
    expected_page_title,
    app_,
):
    service_one["permissions"].append("letter")
    client_request.login(user)

    page = client_request.get("main.choose_template", service_id=service_one["id"], **extra_args)

    expected_nav_links = ["All", "Email", "Text message", "All", "Other"]
    links_in_page = page.select('nav[data-testid="filter-content"] a')

    assert normalize_spaces(page.select_one("h1").text) == expected_page_title

    assert len(links_in_page) == len(expected_nav_links)

    for index, expected_link in enumerate(expected_nav_links):
        assert links_in_page[index].text.strip() == expected_link

    template_links = page.select(".message-name a")

    assert len(template_links) == len(expected_templates)

    for index, expected_template in enumerate(expected_templates):
        assert template_links[index].text.strip() == expected_template

    mock_get_service_templates.assert_called_once_with(SERVICE_ONE_ID)
    mock_get_template_folders.assert_called_once_with(SERVICE_ONE_ID)


def test_choose_template_can_pass_through_an_initial_state_to_templates_and_folders_selection_form(
    client_request,
    mock_get_template_folders,
    mock_get_service_templates,
):
    page = client_request.get(
        "main.choose_template",
        service_id=SERVICE_ONE_ID,
        initial_state="add-new-template",
    )

    templates_and_folders_form = page.find("form")
    assert templates_and_folders_form["data-prev-state"] == "add-new-template"


def test_should_not_show_template_nav_if_only_one_type_of_template(
    client_request,
    mock_get_template_folders,
    mock_get_service_templates_with_only_one_template,
):
    page = client_request.get(
        "main.choose_template",
        service_id=SERVICE_ONE_ID,
    )

    assert not page.select(".pill")


def test_choose_template_page_with_sending_view(
    client_request: ClientRequest,
    mock_get_template_folders,
    mock_get_service_templates,
):
    page = client_request.get("main.choose_template", service_id=SERVICE_ONE_ID, view="sending")
    assert "Create template" not in page.text
    assert "Select template to send" in page.text
    assert not page.select("input[type=checkbox]")
    pill_links = [a["href"] for a in page.select(".pill a")]
    assert all([link.endswith("?view=sending") for link in pill_links])


def test_choose_template_page_without_sending_view(
    client_request: ClientRequest,
    mock_get_template_folders,
    mock_get_service_templates,
):
    page = client_request.get("main.choose_template", service_id=SERVICE_ONE_ID)
    assert "Create template" in page.text
    assert "Select template to send" not in page.text
    assert page.select("input[type=checkbox]")
    pill_links = [a["href"] for a in page.select(".pill a")]
    assert all([not link.endswith("?view=sending") for link in pill_links])


def test_should_not_show_live_search_if_list_of_templates_fits_onscreen(
    client_request, mock_get_template_folders, mock_get_service_templates
):
    page = client_request.get(
        "main.choose_template",
        service_id=SERVICE_ONE_ID,
    )

    assert not page.select(".live-search")


def test_should_show_live_search_if_list_of_templates_taller_than_screen(
    client_request,
    mock_get_template_folders,
    mock_get_more_service_templates_than_can_fit_onscreen,
):
    page = client_request.get(
        "main.choose_template",
        service_id=SERVICE_ONE_ID,
    )
    search = page.select_one(".live-search")

    assert search["data-module"] == "live-search"
    assert search["data-targets"] == "#template-list .template-list-item"

    assert len(page.select(search["data-targets"])) == len(page.select(".message-name")) == 14


def test_should_show_live_search_if_service_has_lots_of_folders(
    client_request,
    mock_get_template_folders,
    mock_get_service_templates,  # returns 4 templates
):
    mock_get_template_folders.return_value = [
        _folder("one", PARENT_FOLDER_ID),
        _folder("two", None, parent=PARENT_FOLDER_ID),
        _folder("three", None, parent=PARENT_FOLDER_ID),
        _folder("four", None, parent=PARENT_FOLDER_ID),
    ]

    page = client_request.get(
        "main.choose_template",
        service_id=SERVICE_ONE_ID,
    )

    count_of_templates_and_folders = len(page.select(".message-name"))
    count_of_folders = len(page.select(".template-list-folder:first-child"))
    count_of_templates = count_of_templates_and_folders - count_of_folders

    assert len(page.select(".live-search")) == 1
    assert count_of_folders == 4
    assert count_of_templates == 4


@pytest.mark.parametrize(
    "extra_permissions, expected_values, expected_labels",
    (
        pytest.param(
            [],
            [
                "email",
                "sms",
            ],
            [
                "Email",
                "Text",
            ],
        ),
        pytest.param(
            ["letter"],
            ["email", "sms"],
            [
                "Email",
                "Text",
            ],
        ),
    ),
)
def test_should_show_new_template_choices_if_service_has_folder_permission(
    client_request: ClientRequest,
    service_one: Service,
    mock_get_service_templates,
    mock_get_template_folders,
    extra_permissions,
    expected_values,
    expected_labels,
):
    service_one.permissions += extra_permissions

    page = client_request.get(
        "main.create_template",
        service_id=SERVICE_ONE_ID,
    )

    if not page.select("#what_type"):
        raise ElementNotFound()

    assert normalize_spaces(page.select_one("#what_type-label").text) == ("Will you send the message by email or text?")
    assert [choice["value"] for choice in page.select("#what_type input[type=radio]")] == expected_values
    assert [normalize_spaces(choice.text) for choice in page.select("#what_type label")] == expected_labels


def test_should_show_page_for_one_template(
    client_request,
    mock_get_service_template,
    fake_uuid,
):
    template_id = fake_uuid
    page = client_request.get(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=template_id,
    )

    content_field = page.select_one("textarea[name=template_content]") or page.select_one("input[name=template_content]")
    assert page.select_one("input[type=text]")["value"] == "Two week reminder"
    assert "Template &lt;em&gt;content&lt;/em&gt; with &amp; entity" in str(content_field)
    assert "priority" not in str(page.select_one("main"))
    mock_get_service_template.assert_called_with(SERVICE_ONE_ID, template_id, None)


def test_caseworker_redirected_to_one_off(
    client_request,
    mock_get_service_templates,
    mock_get_service_template,
    mock_get_limit_stats,
    mocker,
    fake_uuid,
    active_caseworking_user,
):
    client_request.login(active_caseworking_user)
    client_request.get(
        "main.view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _expected_status=302,
        _expected_redirect=url_for(
            "main.send_one_off",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        ),
    )


def test_user_with_only_send_and_view_redirected_to_one_off(
    client_request,
    mock_get_service_templates,
    mock_get_service_template,
    mock_get_limit_stats,
    active_user_with_permissions,
    mocker,
    fake_uuid,
):
    active_user_with_permissions["permissions"][SERVICE_ONE_ID] = [
        "send_messages",
        "view_activity",
    ]
    client_request.login(active_user_with_permissions)
    client_request.get(
        "main.view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _expected_status=302,
        _expected_redirect=url_for(
            "main.send_one_off",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        ),
    )


@pytest.mark.parametrize(
    "letter_branding, expected_link, expected_link_text",
    (
        (
            None,
            partial(url_for, "main.request_letter_branding", from_template=TEMPLATE_ONE_ID),
            "Add logo",
        ),
        (
            TEMPLATE_ONE_ID,
            partial(url_for, "main.edit_template_postage", template_id=TEMPLATE_ONE_ID),
            "Change",
        ),
    ),
)
@pytest.mark.skip(reason="feature not in use")
def test_letter_with_default_branding_has_add_logo_button(
    mocker,
    fake_uuid,
    client_request,
    service_one,
    mock_get_template_folders,
    mock_get_service_letter_template,
    single_letter_contact_block,
    letter_branding,
    expected_link,
    expected_link_text,
):
    mocker.patch("app.main.views.templates.get_page_count_for_letter", return_value=1)
    service_one["permissions"] += ["letter"]
    service_one["letter_branding"] = letter_branding

    page = client_request.get(
        "main.view_template",
        service_id=SERVICE_ONE_ID,
        template_id=TEMPLATE_ONE_ID,
        _test_page_title=False,
    )

    first_edit_link = page.select_one(".template-container a")
    assert first_edit_link["href"] == expected_link(service_id=SERVICE_ONE_ID)
    assert first_edit_link.text == expected_link_text


def test_view_non_letter_template_does_not_display_postage(
    client_request,
    mock_get_service_template,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
):
    current_user.verified_phonenumber = True
    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )
    assert "Postage" not in page.text


def test_edit_letter_template_postage_page_displays_correctly(
    client_request,
    service_one,
    fake_uuid,
    mocker,
):
    mocker.patch("app.service_api_client.get_service_template", return_value=create_letter_template())

    page = client_request.get(
        "main.edit_template_postage",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
    )

    assert page.select_one("h1").text.strip() == "Change postage"
    assert page.select("input[checked]")[0].attrs["value"] == "second"


def test_edit_letter_template_postage_page_404s_if_template_is_not_a_letter(
    client_request,
    service_one,
    mock_get_service_template,
    active_user_with_permissions,
    mocker,
    fake_uuid,
):
    client_request.login(active_user_with_permissions)
    page = client_request.get(
        "main.edit_template_postage",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _expected_status=404,
    )

    assert page.select_one("h1").text.strip() != "Edit postage"


def test_edit_letter_templates_postage_updates_postage(client_request, service_one, mocker, fake_uuid):
    mock_update_template_postage = mocker.patch("app.main.views.templates.service_api_client.update_service_template_postage")
    mocker.patch("app.service_api_client.get_service_template", return_value=create_letter_template())

    client_request.post(
        "main.edit_template_postage",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={"postage": "first"},
    )
    mock_update_template_postage.assert_called_with(SERVICE_ONE_ID, fake_uuid, "first")


@pytest.mark.parametrize(
    "permissions, links_to_be_shown, permissions_warning_to_be_shown",
    [
        (
            ["view_activity"],
            [],
            "If you need to send this text message or edit this template, contact your service manager.",
        ),
        (
            ["manage_api_keys"],
            [],
            None,
        ),
        (
            ["manage_templates"],
            [".edit_service_template"],
            None,
        ),
        (
            ["send_messages", "manage_templates"],
            [".add_recipients", ".edit_service_template"],
            None,
        ),
    ],
)
def test_should_be_able_to_view_a_template_with_links(
    client_request,
    mock_get_service_template,
    mock_get_template_folders,
    mock_get_limit_stats,
    active_user_with_permissions,
    single_letter_contact_block,
    fake_uuid,
    permissions,
    links_to_be_shown,
    permissions_warning_to_be_shown,
):
    active_user_with_permissions["permissions"][SERVICE_ONE_ID] = permissions + ["view_activity"]
    client_request.login(active_user_with_permissions)
    current_user.verified_phonenumber = True

    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )

    assert normalize_spaces(page.select_one("h1").text) == ("Two week reminder")
    assert normalize_spaces(page.select_one("title").text) == ("Two week reminder – Templates - service one – Notify")

    links_in_page = page.select("a")

    for link_to_be_shown in links_to_be_shown:
        assert url_for(
            link_to_be_shown,
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        ) in [a["href"] for a in links_in_page]

    assert normalize_spaces(page.select_one("main p").text) == (permissions_warning_to_be_shown or "To: ((phone number))")


def test_should_show_template_id_on_template_page(
    client_request,
    mock_get_service_template,
    mock_get_template_folders,
    fake_uuid,
    mock_get_limit_stats,
):
    current_user.verified_phonenumber = True
    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )
    assert page.select(".api-key-key")[0].text == fake_uuid


def test_should_show_attachments_widget_on_email_template_page(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    app_,
    service_one,
    mocker,
):
    current_user.verified_phonenumber = True
    service_one["permissions"].append("upload_document")
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        page = client_request.get(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _test_page_title=False,
        )

    with client_request.session_transaction() as session:
        assert session[f"enable_file_attachments_next_url_{SERVICE_ONE_ID}"] == url_for(
            "main.view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        )

    assert page.select_one("#template-attachments") is not None
    assert "viewTemplateAttachmentsNoop" not in str(page)
    assert url_for("main.attach_files", service_id=SERVICE_ONE_ID, template_id=fake_uuid) in str(page)
    assert url_for("main.remove_files", service_id=SERVICE_ONE_ID, template_id=fake_uuid) in str(page)
    assert url_for("main.template_attachment_status", service_id=SERVICE_ONE_ID, template_id=fake_uuid) in str(page)
    assert url_for("main.download_template_attachment", service_id=SERVICE_ONE_ID, template_id=fake_uuid) in str(page)


def test_existing_email_template_preview_keeps_saved_branding_when_service_default_changes(
    client_request, mock_get_template_folders, mock_get_limit_stats, fake_uuid, service_one, app_, mocker
):
    current_user.verified_phonenumber = True
    service_one["default_header_type"] = "custom"
    service_one["default_header_email_branding_id"] = "new-default-logo"
    template = template_json(SERVICE_ONE_ID, fake_uuid, type_="email")
    template.update(
        header_type="custom",
        header_email_branding_id="existing-template-logo",
        footer_type="wordmark",
    )
    mocker.patch("app.service_api_client.get_service_template", return_value={"data": template})
    get_email_branding = mocker.patch(
        "app.email_branding.email_branding_client.get_email_branding",
        side_effect=lambda branding_id: create_email_branding(branding_id, {"logo": f"{branding_id}.png"}),
    )

    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        page = client_request.get(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _test_page_title=False,
        )

    assert "existing-template-logo.png" in str(page)
    assert "new-default-logo.png" not in str(page)
    get_email_branding.assert_called_once_with("existing-template-logo")


def test_should_not_render_unsafe_or_deleted_template_attachments_on_template_page_reload(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    app_,
    service_one,
    mocker,
):
    current_user.verified_phonenumber = True
    service_one["permissions"].append("upload_document")

    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )
    mocker.patch(
        "app.models.service.Service.get_template_attachments",
        return_value=[
            {"id": "uploaded-1", "name": "safe-file.pdf", "status": "uploaded"},
            {"id": "pending-1", "name": "still-scanning.pdf", "status": "pending_virus_scan"},
            {"id": "unsafe-1", "name": "unsafe-file.pdf", "status": "virus_scan_failed"},
            {"id": "deleted-1", "name": "deleted-file.pdf", "status": "deleted"},
        ],
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        page = client_request.get(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _test_page_title=False,
        )

    page_html = str(page)

    assert "safe-file.pdf" in page_html
    assert "still-scanning.pdf" in page_html
    assert "unsafe-file.pdf" not in page_html
    assert "deleted-file.pdf" not in page_html


def test_should_show_attached_files_heading_and_notice_when_upload_document_permission_missing(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    app_,
    mocker,
):
    current_user.verified_phonenumber = True
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        page = client_request.get(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _test_page_title=False,
        )

    assert page.select_one("#template-attachments") is None
    assert page.select_one("[data-testid='attached-files-heading']") is not None
    assert page.select_one("[data-testid='file-attachments-enable-notice']") is not None
    assert page.select_one("[data-testid='file-attachments-enable-form']") is not None
    assert page.select_one("[data-testid='file-attachments-enable-button']") is not None
    assert page.select_one("[data-testid='file-attachments-ask-manager-notice']") is None


def test_should_not_show_attachment_section_on_sms_template(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    app_,
    mocker,
):
    current_user.verified_phonenumber = True
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="sms")},
    )

    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )

    assert page.select_one("[data-testid='attached-files-heading']") is None
    assert page.select_one("[data-testid='file-attachments-enable-notice']") is None
    assert page.select_one("[data-testid='file-attachments-ask-manager-notice']") is None


def test_should_show_ask_manager_notice_without_manage_service_permission(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    app_,
    active_user_manage_template_permission,
    mocker,
):
    current_user.verified_phonenumber = True
    client_request.login(active_user_manage_template_permission)
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        page = client_request.get(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _test_page_title=False,
        )

    assert page.select_one("#template-attachments") is None
    assert page.select_one("[data-testid='attached-files-heading']") is not None
    assert page.select_one("[data-testid='file-attachments-ask-manager-notice']") is not None
    assert page.select_one("[data-testid='file-attachments-enable-form']") is None
    assert page.select_one("[data-testid='file-attachments-enable-button']") is None
    assert page.select_one("[data-testid='file-attachments-enable-notice']") is None


def test_template_attachment_status_route_returns_file_status(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    service_one,
    app_,
    mocker,
):
    current_user.verified_phonenumber = True
    service_one["permissions"].append("upload_document")
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )
    mock_get_file_status = mocker.patch(
        "app.main.views.templates.file_api_client.get_file_status",
        return_value={"status": "pending_virus_scan", "document_id": "file-1"},
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        response = client_request.get(
            ".template_attachment_status",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            file_id="file-1",
            _test_page_title=False,
            _return_response=True,
        )

    assert response.get_json() == {"status": "pending_virus_scan", "document_id": "file-1"}
    mock_get_file_status.assert_called_once_with(SERVICE_ONE_ID, UUID(fake_uuid), "file-1")


def test_template_attachment_download_route_returns_file(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    service_one,
    app_,
    mocker,
):
    current_user.verified_phonenumber = True
    service_one["permissions"].append("upload_document")
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )
    mock_get_file_contents = mocker.patch(
        "app.main.views.templates.file_api_client.get_file_contents",
        return_value={
            "filename": "example-file-1.txt",
            "mime_type": "text/plain",
            "content": b"example content",
        },
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        response = client_request.get(
            ".download_template_attachment",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            file_id="file-1",
            _test_page_title=False,
            _return_response=True,
        )

    assert response.status_code == 200
    assert response.mimetype == "text/plain"
    assert response.data == b"example content"
    assert response.headers["Content-Disposition"] == 'attachment; filename="example-file-1.txt"'
    mock_get_file_contents.assert_called_once_with(SERVICE_ONE_ID, UUID(fake_uuid), "file-1")


@pytest.mark.parametrize(
    "status_code,error_payload,expected_payload",
    [
        (
            400,
            {
                "error": "over_file_limit",
                "current_usage": 5000000,
                "requested": 2000000,
                "limit": 6291456,
            },
            {
                "error": "over_file_limit",
                "current_usage": 5000000,
                "requested": 2000000,
                "limit": 6291456,
            },
        ),
        (
            400,
            {"error": "file_data is not valid base64"},
            {"error": "invalid_file_data"},
        ),
        (
            400,
            {"error": "some other error"},
            {"error": "bad_request", "message": "some other error"},
        ),
        (
            403,
            {},
            {
                "error": "permission_denied",
                "message": "You don't have permission to upload files",
            },
        ),
        (
            404,
            {},
            {
                "error": "template_not_found",
                "message": "The template was not found",
            },
        ),
        (
            500,
            {},
            {
                "error": "server_error",
                "message": "Failed to upload file to storage",
            },
        ),
    ],
)
def test_template_attachment_upload_route_maps_api_errors(
    client_request,
    mock_get_template_folders,
    fake_uuid,
    service_one,
    app_,
    mocker,
    status_code,
    error_payload,
    expected_payload,
):
    current_user.verified_phonenumber = True
    service_one["permissions"].append("upload_document")
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )

    error_response = Mock(status_code=status_code)
    error_response.text = json.dumps(error_payload)
    mocker.patch(
        "app.main.views.templates.file_api_client.create_file",
        side_effect=HTTPError(response=error_response, message="upload failed"),
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        response = client_request.logged_in_client.post(
            url_for("main.attach_files", service_id=SERVICE_ONE_ID, template_id=fake_uuid),
            data={"files": (io.BytesIO(b"file-content"), "test.pdf")},
            content_type="multipart/form-data",
        )

    assert response.status_code == status_code
    assert response.get_json() == expected_payload


def test_template_attachment_upload_continues_after_first_error(
    client_request,
    mock_get_template_folders,
    fake_uuid,
    service_one,
    app_,
    mocker,
):
    current_user.verified_phonenumber = True
    service_one["permissions"].append("upload_document")
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )

    error_response = Mock(status_code=400)
    error_response.text = json.dumps(
        {
            "error": "over_file_limit",
            "current_usage": 5000000,
            "requested": 2000000,
            "limit": 6291456,
        }
    )
    create_file_mock = mocker.patch(
        "app.main.views.templates.file_api_client.create_file",
        side_effect=[
            HTTPError(response=error_response, message="upload failed"),
            {"id": "second-file", "status": "pending_virus_scan"},
        ],
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        response = client_request.logged_in_client.post(
            url_for("main.attach_files", service_id=SERVICE_ONE_ID, template_id=fake_uuid),
            data={
                "files": [
                    (io.BytesIO(b"first-file"), "first.pdf"),
                    (io.BytesIO(b"second-file"), "second.pdf"),
                ]
            },
            content_type="multipart/form-data",
        )

    assert create_file_mock.call_count == 2
    assert response.status_code == 400
    assert response.get_json() == {
        "error": "over_file_limit",
        "current_usage": 5000000,
        "requested": 2000000,
        "limit": 6291456,
        "created_files": [{"id": "second-file", "status": "pending_virus_scan"}],
    }


@pytest.mark.parametrize(
    "route_name, method, route_params, file_api_method",
    [
        (".attach_files", "post", {}, "create_file"),
        (".remove_files", "post", {"file_id": "file-1"}, "delete_file"),
        (".template_attachment_status", "get", {"file_id": "file-1"}, "get_file_status"),
        (".download_template_attachment", "get", {"file_id": "file-1"}, "get_file_contents"),
    ],
)
def test_template_attachment_routes_return_404_when_template_not_in_service(
    client_request,
    mock_get_template_folders,
    fake_uuid,
    service_one,
    app_,
    mocker,
    route_name,
    method,
    route_params,
    file_api_method,
):
    current_user.verified_phonenumber = True
    service_one["permissions"].append("upload_document")
    mocker.patch(
        "app.service_api_client.get_service_template",
        side_effect=HTTPError(response=Mock(status_code=404), message="Template not found"),
    )
    mock_file_api = mocker.patch(f"app.main.views.templates.file_api_client.{file_api_method}")

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        url = url_for(f"main{route_name}", service_id=SERVICE_ONE_ID, template_id=fake_uuid, **route_params)
        if method == "post":
            response = client_request.logged_in_client.post(
                url,
                data={"files": (io.BytesIO(b"POC file"), "idor-poc-test.txt")},
                content_type="multipart/form-data",
            )
        else:
            response = client_request.logged_in_client.get(url)

    assert response.status_code == 404
    mock_file_api.assert_not_called()


@pytest.mark.parametrize(
    "route_name, method, route_params",
    [
        (".attach_files", "post", {}),
        (".remove_files", "post", {"file_id": "file-1"}),
        (".template_attachment_status", "get", {"file_id": "file-1"}),
        (".download_template_attachment", "get", {"file_id": "file-1"}),
    ],
)
def test_template_attachment_routes_return_404_without_upload_document_permission(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    app_,
    route_name,
    method,
    route_params,
):
    current_user.verified_phonenumber = True

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        request_func = getattr(client_request, method)
        response = request_func(
            route_name,
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _expected_status=404,
            _test_page_title=False,
            _return_response=True,
            **route_params,
        )

    if method == "get":
        assert response.status_code == 404


def test_template_attachment_download_returns_404_when_file_not_found(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    service_one,
    app_,
    mocker,
):
    current_user.verified_phonenumber = True
    service_one["permissions"].append("upload_document")
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )
    resp_mock = Mock(status_code=404)
    mocker.patch(
        "app.main.views.templates.file_api_client.get_file_contents",
        side_effect=HTTPError(response=resp_mock, message="File not found"),
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        response = client_request.get(
            ".download_template_attachment",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            file_id="file-1",
            _test_page_title=False,
            _return_response=True,
            _expected_status=404,
        )

    assert response.status_code == 404


def test_template_attachment_download_shows_error_when_file_not_ready(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    service_one,
    app_,
    mocker,
):
    current_user.verified_phonenumber = True
    service_one["permissions"].append("upload_document")
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )
    resp_mock = Mock(status_code=409)
    mocker.patch(
        "app.main.views.templates.file_api_client.get_file_contents",
        side_effect=HTTPError(response=resp_mock, message="File not ready"),
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        response = client_request.get(
            ".download_template_attachment",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            file_id="file-1",
            _test_page_title=False,
            _return_response=True,
            _expected_status=302,
        )

    assert response.status_code == 302
    assert response.location.endswith(f"/services/{SERVICE_ONE_ID}/templates/{fake_uuid}")


def test_template_attachment_download_returns_500_when_api_errors(
    client_request,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    service_one,
    app_,
    mocker,
):
    current_user.verified_phonenumber = True
    service_one["permissions"].append("upload_document")
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )
    resp_mock = Mock(status_code=500)
    mocker.patch(
        "app.main.views.templates.file_api_client.get_file_contents",
        side_effect=HTTPError(response=resp_mock, message="Internal server error"),
    )

    with set_config(app_, "FILE_ATTACH_SERVICES", [SERVICE_ONE_ID]):
        from werkzeug.exceptions import InternalServerError

        with pytest.raises(InternalServerError):
            client_request.logged_in_client.get(
                f"/services/{SERVICE_ONE_ID}/templates/{fake_uuid}/attachments/download/file-1",
            )


def test_should_show_logos_on_template_page(
    client_request,
    fake_uuid,
    mocker,
    service_one,
    mock_get_limit_stats,
    app_,
):
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(SERVICE_ONE_ID, fake_uuid, type_="email")},
    )
    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )

    assert service_one["default_branding_is_french"] is False
    assert service_one["email_branding"] is None

    email_body = str(page.select_one(".email-message-body"))
    email_assets = email_asset_urls(app_.config["ASSET_DOMAIN"])
    assert email_assets["gc-logo-en.png"] in email_body
    assert email_assets["canada-logo.png"] in email_body


def test_should_not_show_send_buttons_on_template_page_for_user_without_permission(
    client_request,
    fake_uuid,
    mock_get_service_template,
    mock_get_limit_stats,
    active_user_view_permissions,
):
    client_request.login(active_user_view_permissions)

    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )

    assert "Ready to send?" not in str(page)
    assert "No, send yourself this message" not in str(page)


def test_should_show_sms_template_with_downgraded_unicode_characters(
    client_request,
    mocker,
    service_one,
    single_letter_contact_block,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
):
    current_user.verified_phonenumber = True
    msg = "here:\tare some “fancy quotes” and zero\u200bwidth\u200bspaces"
    rendered_msg = 'here: are some "fancy quotes" and zerowidthspaces'

    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={"data": template_json(service_one["id"], fake_uuid, type_="sms", content=msg)},
    )

    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )

    assert rendered_msg in page.text


def test_should_show_page_template_with_priority_select_if_platform_admin(
    client_request,
    platform_admin_user,
    mocker,
    mock_get_service_template,
    service_one,
    fake_uuid,
):
    mocker.patch("app.user_api_client.get_users_for_service", return_value=[platform_admin_user])
    mocker.patch("app.template_category_api_client.get_all_template_categories")
    template_id = fake_uuid
    client_request.login(platform_admin_user)
    page = client_request.get(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=template_id,
    )

    content_field = page.select_one("textarea[name=template_content]") or page.select_one("input[name=template_content]")
    assert page.select_one("input[type=text]")["value"] == "Two week reminder"
    assert "Template &lt;em&gt;content&lt;/em&gt; with &amp; entity" in str(content_field)
    assert "Select a priority queue" in str(page.select_one("main"))
    mock_get_service_template.assert_called_with(SERVICE_ONE_ID, template_id, None)


def test_should_show_rich_text_editor_in_rte_mode_for_sms_template_in_every_environment(
    client_request,
    mock_get_service_template,
    fake_uuid,
):
    page = client_request.get(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
    )

    assert page.select_one("#tiptap-editor-template_content") is not None
    assert page.select_one("input[name=template_content]") is not None
    assert page.select_one("textarea[name=template_content]") is None
    assert 'id="tiptap-editor-template_content"' in str(page)


@pytest.mark.parametrize("filetype", ["pdf", "png"])
@pytest.mark.parametrize(
    "view, extra_view_args",
    [
        (".view_letter_template_preview", {}),
        (".view_template_version_preview", {"version": 1}),
    ],
)
def test_should_show_preview_letter_templates(
    view,
    extra_view_args,
    filetype,
    logged_in_client,
    mock_get_service_email_template,
    service_one,
    fake_uuid,
    mocker,
):
    mocked_preview = mocker.patch(
        "app.main.views.templates.TemplatePreview.from_database_object",
        return_value="foo",
    )

    service_id, template_id = service_one["id"], fake_uuid

    response = logged_in_client.get(
        url_for(
            view,
            service_id=service_id,
            template_id=template_id,
            filetype=filetype,
            **extra_view_args,
        )
    )

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "foo"
    mock_get_service_email_template.assert_called_with(service_id, template_id, extra_view_args.get("version"))
    assert mocked_preview.call_args[0][0]["id"] == template_id
    assert mocked_preview.call_args[0][0]["service"] == service_id
    assert mocked_preview.call_args[0][1] == filetype


def test_dont_show_preview_letter_templates_for_bad_filetype(logged_in_client, mock_get_service_template, service_one, fake_uuid):
    resp = logged_in_client.get(
        url_for(
            ".view_letter_template_preview",
            service_id=service_one["id"],
            template_id=fake_uuid,
            filetype="blah",
        )
    )
    assert resp.status_code == 404
    assert mock_get_service_template.called is False


@pytest.mark.parametrize("original_filename, new_filename", [("geo", "geo"), ("no-branding", None)])
def test_letter_branding_preview_image(
    mocker,
    platform_admin_client,
    original_filename,
    new_filename,
):
    mocked_preview = mocker.patch(
        "app.main.views.templates.TemplatePreview.from_example_template",
        return_value="foo",
    )
    resp = platform_admin_client.get(url_for(".letter_branding_preview_image", filename=original_filename))

    mocked_preview.assert_called_with(ANY, new_filename)
    assert resp.get_data(as_text=True) == "foo"


def test_choose_a_template_to_copy(
    client_request,
    mock_get_service_templates,
    mock_get_template_folders,
    mock_get_just_services_for_user,
):
    page = client_request.get(
        "main.choose_template_to_copy",
        service_id=SERVICE_ONE_ID,
    )

    assert page.select(".folder-heading") == []

    expected = [
        ("Service 1 6 templates"),
        ("Service 1 Copy sms_template_one into service one Text message template"),
        ("Service 1 Copy sms_template_two into service one Text message template"),
        ("Service 1 Copy email_template_one into service one Email template"),
        ("Service 1 Copy email_template_two into service one Email template"),
        ("Service 1 Copy letter_template_one into service one Letter template"),
        ("Service 1 Copy letter_template_two into service one Letter template"),
        ("Service 2 6 templates"),
        ("Service 2 Copy sms_template_one into service one Text message template"),
        ("Service 2 Copy sms_template_two into service one Text message template"),
        ("Service 2 Copy email_template_one into service one Email template"),
        ("Service 2 Copy email_template_two into service one Email template"),
        ("Service 2 Copy letter_template_one into service one Letter template"),
        ("Service 2 Copy letter_template_two into service one Letter template"),
    ]
    actual = page.select(".template-list-item")

    assert len(actual) == len(expected)

    for actual, expected in zip(actual, expected):
        assert normalize_spaces(actual.text) == expected

    links = page.select("main nav a")
    assert links[0]["href"] == url_for(
        "main.choose_template_to_copy",
        service_id=SERVICE_ONE_ID,
        from_service=SERVICE_TWO_ID,
    )
    assert links[1]["href"] == url_for(
        "main.choose_template_to_copy",
        service_id=SERVICE_ONE_ID,
        from_service=SERVICE_TWO_ID,
    )
    assert links[2]["href"] == url_for(
        "main.copy_template",
        service_id=SERVICE_ONE_ID,
        template_id=TEMPLATE_ONE_ID,
        from_service=SERVICE_TWO_ID,
    )


def test_choose_a_template_to_copy_when_user_has_one_service(
    client_request,
    mock_get_service_templates,
    mock_get_template_folders,
    mock_get_empty_organisations_and_one_service_for_user,
):
    page = client_request.get(
        "main.choose_template_to_copy",
        service_id=SERVICE_ONE_ID,
    )

    assert page.select(".folder-heading") == []

    expected = [
        ("Copy sms_template_one into service one Text message template"),
        ("Copy sms_template_two into service one Text message template"),
        ("Copy email_template_one into service one Email template"),
        ("Copy email_template_two into service one Email template"),
        ("Copy letter_template_one into service one Letter template"),
        ("Copy letter_template_two into service one Letter template"),
    ]
    actual = page.select(".template-list-item")

    assert len(actual) == len(expected)

    for actual, expected in zip(actual, expected):
        assert normalize_spaces(actual.text) == expected

    assert page.select("main nav a")[0]["href"] == url_for(
        "main.copy_template",
        service_id=SERVICE_ONE_ID,
        template_id=TEMPLATE_ONE_ID,
        from_service=SERVICE_TWO_ID,
    )


def test_choose_a_template_to_copy_from_folder_within_service(
    mocker,
    client_request,
    mock_get_template_folders,
    mock_get_non_empty_organisations_and_services_for_user,
):
    mock_get_template_folders.return_value = [
        _folder("Parent folder", PARENT_FOLDER_ID),
        _folder("Child folder empty", CHILD_FOLDER_ID, parent=PARENT_FOLDER_ID),
        _folder("Child folder non-empty", FOLDER_TWO_ID, parent=PARENT_FOLDER_ID),
    ]
    mocker.patch(
        "app.service_api_client.get_service_templates",
        return_value={
            "data": [
                _template(
                    "sms",
                    "Should not appear in list (at service root)",
                ),
                _template(
                    "sms",
                    "Should appear in list (at same level)",
                    parent=PARENT_FOLDER_ID,
                ),
                _template(
                    "sms",
                    "Should appear in list (nested)",
                    parent=FOLDER_TWO_ID,
                    template_id=TEMPLATE_ONE_ID,
                ),
            ]
        },
    )
    page = client_request.get(
        "main.choose_template_to_copy",
        service_id=SERVICE_ONE_ID,
        from_service=SERVICE_ONE_ID,
        from_folder=PARENT_FOLDER_ID,
    )

    assert normalize_spaces(page.select_one(".folder-heading").text) == ("service one Parent folder")
    breadcrumb_links = page.select(".folder-heading a")
    assert len(breadcrumb_links) == 1
    assert breadcrumb_links[0]["href"] == url_for(
        "main.choose_template_to_copy",
        service_id=SERVICE_ONE_ID,
        from_service=SERVICE_ONE_ID,
    )

    expected = [
        ("Child folder empty Empty"),
        ("Child folder non-empty 1 template"),
        ("Child folder non-empty Copy Should appear in list (nested) into service one Text message template"),
        ("Copy Should appear in list (at same level) into service one Text message template"),
    ]
    actual = page.select(".template-list-item")

    assert len(actual) == len(expected)

    for actual, expected in zip(actual, expected):
        assert normalize_spaces(actual.text) == expected

    links = page.select("main nav#template-list a")
    assert links[0]["href"] == url_for(
        "main.choose_template_to_copy",
        service_id=SERVICE_ONE_ID,
        from_service=SERVICE_ONE_ID,
        from_folder=CHILD_FOLDER_ID,
    )
    assert links[1]["href"] == url_for(
        "main.choose_template_to_copy",
        service_id=SERVICE_ONE_ID,
        from_service=SERVICE_ONE_ID,
        from_folder=FOLDER_TWO_ID,
    )
    assert links[2]["href"] == url_for(
        "main.choose_template_to_copy",
        service_id=SERVICE_ONE_ID,
        from_folder=FOLDER_TWO_ID,
    )
    assert links[3]["href"] == url_for(
        "main.copy_template",
        service_id=SERVICE_ONE_ID,
        template_id=TEMPLATE_ONE_ID,
        from_service=SERVICE_ONE_ID,
    )


@pytest.mark.parametrize(
    "existing_template_names, expected_name",
    (
        (["Two week reminder"], "Two week reminder (copy)"),
        (["Two week reminder (copy)"], "Two week reminder (copy 2)"),
        (
            ["Two week reminder", "Two week reminder (copy)"],
            "Two week reminder (copy 2)",
        ),
        (
            ["Two week reminder (copy 8)", "Two week reminder (copy 9)"],
            "Two week reminder (copy 10)",
        ),
        (
            ["Two week reminder (copy)", "Two week reminder (copy 9)"],
            "Two week reminder (copy 10)",
        ),
        (
            ["Two week reminder (copy)", "Two week reminder (copy 10)"],
            "Two week reminder (copy 2)",
        ),
    ),
)
def test_load_edit_template_with_copy_of_template(
    client_request,
    active_user_with_permission_to_two_services,
    mock_get_service_templates,
    mock_get_service_email_template,
    mock_get_non_empty_organisations_and_services_for_user,
    mock_get_template_categories,
    existing_template_names,
    expected_name,
):
    mock_get_service_templates.side_effect = lambda service_id: {
        "data": [{"name": existing_template_name, "template_type": "sms"} for existing_template_name in existing_template_names]
    }
    client_request.login(active_user_with_permission_to_two_services)
    page = client_request.get(
        "main.copy_template",
        service_id=SERVICE_ONE_ID,
        template_id=TEMPLATE_ONE_ID,
        from_service=SERVICE_TWO_ID,
    )

    assert page.select_one("form")["method"] == "post"

    assert page.select_one("input")["value"] == (expected_name)
    assert page.select_one("textarea").text == ("\r\nYour ((thing)) is due soon")
    mock_get_service_email_template.assert_called_once_with(
        SERVICE_TWO_ID,
        TEMPLATE_ONE_ID,
    )


def test_copy_template_loads_template_from_within_subfolder(
    client_request,
    active_user_with_permission_to_two_services,
    mock_get_service_templates,
    mock_get_template_categories,
    mock_get_non_empty_organisations_and_services_for_user,
    mocker,
):
    template = template_json(SERVICE_TWO_ID, TEMPLATE_ONE_ID, name="foo", folder=PARENT_FOLDER_ID)

    mock_get_service_template = mocker.patch("app.service_api_client.get_service_template", return_value={"data": template})
    mock_get_template_folder = mocker.patch(
        "app.template_folder_api_client.get_template_folder",
        return_value=_folder("Parent folder", PARENT_FOLDER_ID),
    )
    client_request.login(active_user_with_permission_to_two_services)

    page = client_request.get(
        "main.copy_template",
        service_id=SERVICE_ONE_ID,
        template_id=TEMPLATE_ONE_ID,
        from_service=SERVICE_TWO_ID,
    )

    assert page.select_one("input")["value"] == "foo (copy)"
    mock_get_service_template.assert_called_once_with(SERVICE_TWO_ID, TEMPLATE_ONE_ID)
    mock_get_template_folder.assert_called_once_with(SERVICE_TWO_ID, PARENT_FOLDER_ID)


def test_cant_copy_template_from_non_member_service(
    client_request,
    mock_get_service_email_template,
    mock_get_organisations_and_services_for_user,
):
    client_request.get(
        "main.copy_template",
        service_id=SERVICE_ONE_ID,
        template_id=TEMPLATE_ONE_ID,
        from_service=SERVICE_TWO_ID,
        _expected_status=403,
    )
    assert mock_get_service_email_template.call_args_list == []


@pytest.mark.parametrize(
    "endpoint, data, expected_error",
    (
        (
            "main.create_template",
            {
                "what_type": "email",
            },
            "Sending emails has been disabled for your service.",
        ),
        (
            "main.create_template",
            {
                "what_type": "sms",
            },
            "Sending text messages has been disabled for your service.",
        ),
    ),
)
def test_should_not_allow_creation_of_template_through_form_without_correct_permission(
    client_request: ClientRequest,
    service_one: Service,
    mock_get_service_templates,
    mock_get_template_folders,
    endpoint,
    data,
    expected_error,
):
    service_one["permissions"] = []
    page = client_request.post(
        endpoint,
        service_id=SERVICE_ONE_ID,
        _data=data,
        _follow_redirects=True,
    )
    assert normalize_spaces(page.select("main p")[0].text) == expected_error
    assert page.select(".back-link")[0].text == "Back"
    assert page.select(".back-link")[0]["href"] == url_for(
        ".choose_template",
        service_id=SERVICE_ONE_ID,
        template_id="0",
    )


@pytest.mark.parametrize("type_of_template", ["email", "sms"])
def test_should_not_allow_creation_of_a_template_without_correct_permission(
    client_request,
    service_one,
    mocker,
    mock_get_template_categories,
    type_of_template,
):
    service_one["permissions"] = []
    template_description = {"sms": "text messages", "email": "emails"}

    page = client_request.get(
        ".add_service_template",
        service_id=SERVICE_ONE_ID,
        template_type=type_of_template,
        _follow_redirects=True,
    )
    assert page.select("main p")[0].text.strip() == "Sending {} has been disabled for your service.".format(
        template_description[type_of_template]
    )
    assert page.select(".back-link")[0].text == "Back"
    assert page.select(".back-link")[0]["href"] == url_for(
        ".choose_template",
        service_id=service_one["id"],
        template_id="0",
    )


@pytest.mark.parametrize(
    "template_data,  expected_status_code",
    [
        (create_email_template(), 200),
        (create_sms_template(), 200),
        (create_letter_template(), 302),
    ],
)
def test_should_redirect_to_one_off_if_template_type_is_letter(
    client_request,
    multiple_reply_to_email_addresses,
    multiple_sms_senders,
    fake_uuid,
    mocker,
    template_data,
    expected_status_code,
):
    mocker.patch("app.service_api_client.get_service_template", return_value=template_data)

    client_request.get(
        ".set_sender",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _expected_status=expected_status_code,
    )


def test_should_redirect_when_saving_a_template(
    client_request,
    mock_get_template_categories,
    mock_update_service_template,
    mock_get_limit_stats,
    fake_uuid,
    app_,
    mocker,
):
    current_user.verified_phonenumber = True
    mock_get_service_template_with_process_type(mocker, DEFAULT_PROCESS_TYPE, None)
    name = "new name"
    content = "template <em>content</em> with & entity"

    page = client_request.post(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "id": fake_uuid,
            "name": name,
            "template_content": content,
            "template_type": "sms",
            "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
            "service": SERVICE_ONE_ID,
            "process_type": None,
        },
        _follow_redirects=True,
    )

    flash_banner = page.select_one(".banner-default-with-tick").string.strip()
    assert flash_banner == f"‘{name}’ template saved"
    # self, id_, name, type_, content, service_id, subject=None, process_type=None, template_category_id=None
    mock_update_service_template.assert_called_with(
        fake_uuid,
        name,
        "sms",
        content,
        SERVICE_ONE_ID,
        None,
        None,
        DEFAULT_TEMPLATE_CATEGORY_LOW,
        False,
        use_custom_unsubscribe_url=None,
    )


@pytest.mark.parametrize("process_type", [TemplateProcessTypes.NORMAL.value, TemplateProcessTypes.PRIORITY.value])
def test_should_edit_content_when_process_type_is_set_not_platform_admin(
    client_request, mocker, mock_update_service_template, mock_get_template_categories, fake_uuid, process_type, app_
):
    mock_get_service_template_with_process_type(mocker, process_type, process_type)
    client_request.post(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "id": fake_uuid,
            "name": "new name",
            "template_content": "new template <em>content</em> with & entity",
            "template_type": "sms",
            "template_category_id": TESTING_TEMPLATE_CATEGORY,
            "service": SERVICE_ONE_ID,
            "process_type": process_type,
            "process_type_column": process_type,
            "button_pressed": "save",
        },
        _expected_status=302,
        _expected_redirect=url_for(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        ),
    )
    mock_update_service_template.assert_called_with(
        fake_uuid,
        "new name",
        "sms",
        "new template <em>content</em> with & entity",
        SERVICE_ONE_ID,
        None,
        process_type,
        TESTING_TEMPLATE_CATEGORY,
        False,
        use_custom_unsubscribe_url=None,
    )


def test_should_not_allow_template_edits_without_correct_permission(
    client_request,
    mock_get_service_template,
    service_one,
    fake_uuid,
):
    service_one["permissions"] = ["email"]

    page = client_request.get(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _follow_redirects=True,
    )

    assert page.select("main p")[0].text.strip() == "Sending text messages has been disabled for your service."
    assert page.select(".back-link")[0].text == "Back"
    assert page.select(".back-link")[0]["href"] == url_for(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
    )


@pytest.mark.parametrize("process_type", [TemplateProcessTypes.NORMAL.value, TemplateProcessTypes.PRIORITY.value])
def test_should_403_when_edit_template_with_non_default_process_type_for_non_platform_admin(
    client,
    active_user_with_permissions,
    mocker,
    mock_get_service_template,
    mock_update_service_template,
    fake_uuid,
    process_type,
    service_one,
):
    service = service_one
    client.login(active_user_with_permissions, mocker, service)
    mocker.patch(
        "app.user_api_client.get_users_for_service",
        return_value=[active_user_with_permissions],
    )
    template_id = fake_uuid
    data = {
        "id": template_id,
        "name": "new name",
        "template_content": "template <em>content</em> with & entity",
        "template_type": "sms",
        "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
        "service": service["id"],
        "process_type": process_type,
    }
    response = client.post(
        url_for(".edit_service_template", service_id=service["id"], template_id=template_id),
        data=data,
    )
    assert response.status_code == 403
    mock_update_service_template.called == 0


@pytest.mark.parametrize("process_type", [TemplateProcessTypes.NORMAL.value, TemplateProcessTypes.PRIORITY.value])
def test_should_403_when_create_template_with_non_default_process_type_for_non_platform_admin(
    client,
    active_user_with_permissions,
    mocker,
    mock_get_service_template,
    mock_update_service_template,
    mock_get_template_categories,
    fake_uuid,
    process_type,
    service_one,
):
    service = service_one
    client.login(active_user_with_permissions, mocker, service)
    mocker.patch(
        "app.user_api_client.get_users_for_service",
        return_value=[active_user_with_permissions],
    )
    template_id = fake_uuid
    data = {
        "id": template_id,
        "name": "new name",
        "template_content": "template <em>content</em> with & entity",
        "template_type": "sms",
        "template_category_id": TESTING_TEMPLATE_CATEGORY,
        "service": service["id"],
        "process_type": process_type,
    }
    response = client.post(
        url_for(".add_service_template", service_id=service["id"], template_type="sms"),
        data=data,
    )
    assert response.status_code == 403
    mock_update_service_template.called == 0


@pytest.mark.parametrize(
    "template_data, template_type, expected_paragraphs",
    [
        (
            create_email_template(),
            "email",
            [
                "You removed ((date))",
                "You added ((name))",
                "When you send messages using this template you’ll need 3 columns of data:",
            ],
        ),
        (
            create_letter_template_with_variables(),
            "letter",
            [
                "You removed ((date))",
                "You added ((name))",
                "When you send messages using this template you’ll need 9 columns of data:",
            ],
        ),
    ],
)
def test_should_show_interstitial_when_making_breaking_change(
    client_request,
    mock_update_service_template,
    mock_get_user_by_email,
    mock_get_template_categories,
    fake_uuid,
    mocker,
    template_data,
    template_type,
    expected_paragraphs,
):
    mocker.patch("app.service_api_client.get_service_template", return_value=template_data)

    data = {
        "id": template_data["data"]["id"],
        "name": "new name",
        "template_content": "hello lets talk about ((thing))",
        "template_type": template_type,
        "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
        "subject": "reminder '\" <span> & ((name))",
        "service": SERVICE_ONE_ID,
        "process_type": DEFAULT_PROCESS_TYPE,
    }

    if template_type == "letter":
        data["postage"] = "None"

    page = client_request.post(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=template_data["data"]["id"],
        _data=data,
        _expected_status=200,
    )

    assert page.h1.string.strip() == "Confirm changes"
    assert page.find("a", {"class": "back-link"})["href"] == url_for(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=template_data["data"]["id"],
    )
    for index, p in enumerate(expected_paragraphs):
        assert normalize_spaces(page.select("main p")[index].text) == p

    for key, value in {
        "name": "new name",
        "subject": "reminder '\" <span> & ((name))",
        "template_content": "hello lets talk about ((thing))",
        "confirm": "true",
    }.items():
        assert page.find("input", {"name": key})["value"] == value

    # BeautifulSoup returns the value attribute as unencoded, let’s make
    # sure that it is properly encoded in the HTML
    assert str(page.find("input", {"name": "subject"})) == (
        """<input name="subject" type="hidden" value="reminder '&quot; &lt;span&gt; &amp; ((name))"/>"""
    )


def test_removing_placeholders_is_not_a_breaking_change(
    client_request,
    mock_get_service_email_template,
    mock_update_service_template,
    mock_get_template_categories,
    fake_uuid,
):
    existing_template = mock_get_service_email_template(0, 0)["data"]
    client_request.post(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "name": existing_template["name"],
            "template_content": "no placeholders",
            "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
            "subject": existing_template["subject"],
            "button_pressed": "save",
        },
        _expected_status=302,
        _expected_redirect=url_for(
            "main.view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        ),
    )
    assert mock_update_service_template.called is True


@pytest.mark.parametrize("template_type", ["sms", "email"])
def test_should_not_update_if_template_name_too_long(
    client_request,
    template_type,
    fake_uuid,
    mocker,
    mock_update_service_template_400_name_too_long,
    mock_get_template_categories,
    app_,
):
    mock_get_service_template_with_process_type(mocker, DEFAULT_PROCESS_TYPE, None)
    template_data = {
        "id": fake_uuid,
        "service": SERVICE_ONE_ID,
        "name": "new name",
        "template_content": "template content!!",
        "template_type": template_type,
        "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
        "process_type": TC_PRIORITY_VALUE,
    }
    if template_type == "email":
        template_data.update({"subject": "subject"})

    page = client_request.post(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data=template_data,
        _expected_status=200,
    )
    assert "Template name must be less than 256 characters" in page.text


@pytest.mark.parametrize("template_type", ["sms", "email"])
def test_should_not_create_if_template_name_too_long(
    client_request, template_type, mock_create_service_template_400_name_too_long, mock_get_template_categories, app_
):
    template_data = {
        "name": "new name",
        "template_content": "template content",
        "template_type": template_type,
        "template_category_id": TESTING_TEMPLATE_CATEGORY,
        "service": SERVICE_ONE_ID,
        "process_type": None,
    }
    if template_type == "email":
        template_data.update({"subject": "subject"})

    page = client_request.post(
        ".add_service_template",
        service_id=SERVICE_ONE_ID,
        template_type=template_type,
        _data=template_data,
        _expected_status=200,
    )
    assert "Template name must be less than 256 characters" in page.text


def test_should_not_create_too_big_template(
    client_request,
    mock_get_service_template,
    mock_create_service_template_content_too_big,
    mock_get_template_categories,
    fake_uuid,
    app_,
):
    page = client_request.post(
        ".add_service_template",
        service_id=SERVICE_ONE_ID,
        template_type="sms",
        _data={
            "name": "new name",
            "template_content": "template content",
            "template_type": "sms",
            "template_category_id": TESTING_TEMPLATE_CATEGORY,
            "service": SERVICE_ONE_ID,
            "process_type": None,
        },
        _expected_status=200,
    )
    assert "Too many characters" in page.text


def test_should_not_update_too_big_template(
    mocker, client_request, mock_get_service_template, mock_update_service_template_400_content_too_big, fake_uuid, app_
):
    mock_get_service_template_with_process_type(mocker, DEFAULT_PROCESS_TYPE, None)
    page = client_request.post(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "id": fake_uuid,
            "name": "new name",
            "template_content": "template content",
            "service": SERVICE_ONE_ID,
            "template_type": "sms",
            "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
            "process_type": TC_PRIORITY_VALUE,
        },
        _expected_status=200,
    )
    assert "Too many characters" in page.text


def test_should_redirect_when_saving_a_template_email(
    client_request,
    mock_get_service_email_template,
    mock_update_service_template,
    mock_get_template_categories,
    mock_get_user_by_email,
    fake_uuid,
    app_,
):
    name = "new name"
    content = "template <em>content</em> with & entity ((thing)) ((date))"
    subject = "subject & entity"
    client_request.post(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "id": fake_uuid,
            "name": name,
            "template_content": content,
            "template_type": "email",
            "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
            "service": SERVICE_ONE_ID,
            "subject": subject,
            "process_type": DEFAULT_PROCESS_TYPE,
            "button_pressed": "save",
        },
        _expected_status=302,
        _expected_redirect=url_for(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        ),
    )
    mock_update_service_template.assert_called_with(
        fake_uuid,
        name,
        "email",
        content,
        SERVICE_ONE_ID,
        subject,
        DEFAULT_PROCESS_TYPE,
        DEFAULT_TEMPLATE_CATEGORY_LOW,
        False,
        use_custom_unsubscribe_url=False,
    )


def test_should_redirect_when_previewing_a_template_email(
    client_request,
    mock_get_service_email_template,
    mock_update_service_template,
    mock_get_template_categories,
    mock_get_user_by_email,
    fake_uuid,
):
    name = "new name"
    content = "template <em>content</em> with & entity ((thing)) ((date))"
    subject = "subject & entity"
    client_request.post(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "id": fake_uuid,
            "name": name,
            "template_content": content,
            "template_type": "email",
            "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
            "service": SERVICE_ONE_ID,
            "subject": subject,
            "process_type": DEFAULT_PROCESS_TYPE,
            "button_pressed": "preview",
        },
        _expected_status=302,
        _expected_redirect=url_for(
            ".preview_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        ),
    )


@pytest.mark.parametrize("redis_initialized", (True, False))
def test_preview_page_contains_preview(
    redis_initialized, client_request, app_, mock_get_service_email_template, mock_get_user_by_email, fake_uuid, mocker
):
    preview_data = {
        "name": "test name",
        "subject": "test subject",
        "content": "test content",
        "template_type": "email",
        "id": fake_uuid,
    }
    mocker.patch(
        "app.models.service.Service.get_template_with_user_permission_or_403",
        return_value=preview_data,
    )
    mocker.patch(
        "app.main.views.templates.get_preview_data",
        return_value=preview_data if redis_initialized else {},
    )

    page = client_request.get(
        ".preview_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )

    assert "test name" in page.text
    assert "test subject" in page.text
    assert "test content" in page.text

    email_body = str(page.select_one(".email-message-body"))
    email_assets = email_asset_urls(app_.config["ASSET_DOMAIN"])
    assert email_assets["gc-logo-en.png"] in email_body
    assert email_assets["canada-logo.png"] in email_body


def test_preview_edit_button_should_redirect_to_edit_page(
    client_request, mock_get_service_email_template, mock_get_user_by_email, fake_uuid, mocker
):
    preview_data = {
        "name": "template 1",
        "content": "hi there",
        "subject": "test subject",
        "template_type": "email",
        "id": fake_uuid,
    }
    mocker.patch(
        "app.main.views.templates.get_preview_data",
        return_value=preview_data,
    )

    client_request.post(
        ".preview_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "button_pressed": "edit",
        },
        _expected_status=302,
        _expected_redirect=url_for(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        ),
    )


def test_preview_edit_button_should_redirect_to_add_page(
    client_request, mock_get_service_email_template, mock_get_user_by_email, fake_uuid, mocker
):
    preview_data = {
        "name": "template 1",
        "content": "hi there",
        "subject": "test subject",
        "template_type": "email",
        "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
        "folder": "",
        "id": None,
    }
    mocker.patch(
        "app.main.views.templates.get_preview_data",
        return_value=preview_data,
    )

    client_request.post(
        ".preview_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "button_pressed": "edit",
        },
        _expected_status=302,
        _expected_redirect=url_for(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=None,
            template_type="email",
            template_folder_id="",
        ),
    )


@pytest.mark.parametrize("id", (sample_uuid(), None))
def test_preview_has_correct_back_link(
    id, client_request, app_, mock_get_service_email_template, mock_get_user_by_email, fake_uuid, mocker
):
    preview_data = {
        "name": "test name",
        "subject": "test subject",
        "content": "test content",
        "template_type": "email",
        "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
        "folder": "",
        "id": id,
    }
    mocker.patch(
        "app.main.views.templates.get_preview_data",
        return_value=preview_data,
    )

    page = client_request.get(
        ".preview_template",
        service_id=SERVICE_ONE_ID,
        template_id=id,
        _test_page_title=False,
    )

    expected_back_url = (
        url_for(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=id,
        )
        if id
        else url_for(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=id,
            template_type="email",
            template_folder_id="",
        )
    )
    assert page.select(".back-link")[0]["href"] == expected_back_url


def test_preview_should_update_and_redirect_on_save(client_request, mock_update_service_template, fake_uuid, mocker, app_):
    preview_data = {
        "name": "test name",
        "content": "test content",
        "subject": "test subject",
        "template_type": "email",
        "process_type": DEFAULT_PROCESS_TYPE,
        "id": fake_uuid,
        "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
        "text_direction_rtl": False,
    }
    mocker.patch(
        "app.main.views.templates.get_preview_data",
        return_value=preview_data,
    )

    client_request.post(
        ".preview_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "button_pressed": "save",
        },
        _expected_status=302,
        _expected_redirect=url_for(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        ),
    )
    mock_update_service_template.assert_called_with(
        fake_uuid,
        "test name",
        "email",
        "test content",
        SERVICE_ONE_ID,
        "test subject",
        DEFAULT_PROCESS_TYPE,
        DEFAULT_TEMPLATE_CATEGORY_LOW,
        False,
        use_custom_unsubscribe_url=None,
    )


def test_preview_should_create_and_redirect_on_save(client_request, mock_create_service_template, fake_uuid, mocker, app_):
    preview_data = {
        "name": "test name",
        "content": "test content",
        "subject": "test subject",
        "template_type": "email",
        "process_type": DEFAULT_PROCESS_TYPE,
        "folder": None,
        "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
    }
    mocker.patch(
        "app.main.views.templates.get_preview_data",
        return_value=preview_data,
    )

    client_request.post(
        ".preview_template",
        service_id=SERVICE_ONE_ID,
        _data={
            "button_pressed": "save",
        },
        _expected_status=302,
        _expected_redirect=url_for(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        ),
    )
    mock_create_service_template.assert_called_with(
        "test name",
        "email",
        "test content",
        SERVICE_ONE_ID,
        "test subject",
        DEFAULT_PROCESS_TYPE,
        None,
        DEFAULT_TEMPLATE_CATEGORY_LOW,
        use_custom_unsubscribe_url=None,
    )


def test_should_show_delete_template_page_with_time_block(
    client_request,
    mock_get_service_template,
    mock_get_template_folders,
    mock_get_limit_stats,
    mocker,
    fake_uuid,
):
    current_user.verified_phonenumber = True
    with freeze_time("2012-01-01 12:00:00"):
        template = template_json("1234", "1234", "Test template", "sms", "Something very interesting")
        notification = single_notification_json("1234", template=template)

        mocker.patch(
            "app.template_statistics_client.get_template_statistics_for_template",
            return_value=notification,
        )

    with freeze_time("2012-01-01 12:10:00"):
        page = client_request.get(
            ".delete_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _test_page_title=False,
        )
    assert "Are you sure you want to delete ‘Two week reminder’?" in page.select(".banner-dangerous")[0].text
    assert normalize_spaces(page.select(".banner-dangerous p")[0].text) == ("This template was last used 10 minutes ago.")
    assert normalize_spaces(page.select(".sms-message-wrapper")[0].text) == (
        "service one: Template <em>content</em> with & entity"
    )
    mock_get_service_template.assert_called_with(SERVICE_ONE_ID, fake_uuid, None)


def test_should_show_delete_template_page_with_time_block_for_empty_notification(
    client_request, mock_get_service_template, mock_get_template_folders, mocker, fake_uuid, mock_get_limit_stats
):
    current_user.verified_phonenumber = True
    with freeze_time("2012-01-08 12:00:00"):
        template = template_json("1234", "1234", "Test template", "sms", "Something very interesting")
        single_notification_json("1234", template=template)
        mocker.patch(
            "app.template_statistics_client.get_template_statistics_for_template",
            return_value=None,
        )

    with freeze_time("2012-01-01 11:00:00"):
        page = client_request.get(
            ".delete_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _test_page_title=False,
        )
    assert "Are you sure you want to delete ‘Two week reminder’?" in page.select(".banner-dangerous")[0].text
    assert normalize_spaces(page.select(".banner-dangerous p")[0].text) == (
        "This template was last used more than seven days ago."
    )
    assert normalize_spaces(page.select(".sms-message-wrapper")[0].text) == (
        "service one: Template <em>content</em> with & entity"
    )
    mock_get_service_template.assert_called_with(SERVICE_ONE_ID, fake_uuid, None)


def test_should_show_delete_template_page_with_never_used_block(
    client_request,
    mock_get_service_template,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
    mocker,
):
    current_user.verified_phonenumber = True
    mocker.patch(
        "app.template_statistics_client.get_template_statistics_for_template",
        side_effect=HTTPError(response=Mock(status_code=404), message="Default message"),
    )
    page = client_request.get(
        ".delete_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )
    assert "Are you sure you want to delete ‘Two week reminder’?" in page.select(".banner-dangerous")[0].text
    assert not page.select(".banner-dangerous p")
    assert normalize_spaces(page.select(".sms-message-wrapper")[0].text) == (
        "service one: Template <em>content</em> with & entity"
    )
    mock_get_service_template.assert_called_with(SERVICE_ONE_ID, fake_uuid, None)


@pytest.mark.parametrize("parent", (PARENT_FOLDER_ID, None))
def test_should_redirect_when_deleting_a_template(
    mocker,
    client_request,
    mock_delete_service_template,
    mock_get_template_folders,
    parent,
):
    mock_get_template_folders.return_value = [
        {
            "id": PARENT_FOLDER_ID,
            "name": "Folder",
            "parent": None,
            "users_with_permission": [ANY],
        }
    ]
    mock_get_service_template = mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={
            "data": _template(
                "sms",
                "Hello",
                parent=parent,
            )
        },
    )

    client_request.post(
        ".delete_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=TEMPLATE_ONE_ID,
        _expected_status=302,
        _expected_redirect=url_for(
            ".choose_template",
            service_id=SERVICE_ONE_ID,
            template_folder_id=parent,
        ),
    )

    mock_get_service_template.assert_called_with(SERVICE_ONE_ID, TEMPLATE_ONE_ID, None)
    mock_delete_service_template.assert_called_with(SERVICE_ONE_ID, TEMPLATE_ONE_ID)


@freeze_time("2016-01-01T15:00")
def test_should_show_page_for_a_deleted_template(
    client_request,
    mock_get_template_folders,
    mock_get_deleted_template,
    single_letter_contact_block,
    mock_get_user,
    mock_get_user_by_email,
    mock_has_permissions,
    mock_notification_counts_client,
    fake_uuid,
):
    template_id = fake_uuid
    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=template_id,
        _test_page_title=False,
    )

    content = str(page)
    assert (
        url_for(
            "main.edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        )
        not in content
    )
    assert url_for("main.send_test", service_id=SERVICE_ONE_ID, template_id=fake_uuid) not in content
    assert page.select("p.hint")[0].text.strip() == "This template was deleted 2016-01-01 15:00:00.000000."
    assert "Delete this template" not in page.select_one("main").text

    mock_get_deleted_template.assert_called_with(SERVICE_ONE_ID, template_id, None)


@pytest.mark.parametrize(
    "route",
    [
        "main.create_template",
        "main.add_service_template",
        "main.edit_service_template",
        "main.delete_service_template",
    ],
)
def test_route_permissions(
    route,
    mocker,
    app_,
    client,
    api_user_active,
    service_one,
    mock_get_service_template,
    mock_get_template_folders,
    mock_get_template_statistics_for_template,
    mock_get_template_categories,
    mock_get_limit_stats,
    fake_uuid,
):
    validate_route_permission(
        mocker,
        app_,
        "GET",
        200,
        url_for(
            route,
            service_id=service_one["id"],
            template_type="sms",
            template_id=fake_uuid,
        ),
        ["manage_templates"],
        api_user_active,
        service_one,
    )


def test_route_permissions_for_choose_template(
    mocker,
    app_,
    client,
    api_user_active,
    mock_get_template_folders,
    service_one,
    mock_get_service_templates,
):
    mocker.patch("app.job_api_client.get_job")
    validate_route_permission(
        mocker,
        app_,
        "GET",
        200,
        url_for(
            "main.choose_template",
            service_id=service_one["id"],
        ),
        [],
        api_user_active,
        service_one,
    )


@pytest.mark.parametrize(
    "route",
    [
        "main.create_template",
        "main.add_service_template",
        "main.edit_service_template",
        "main.delete_service_template",
    ],
)
def test_route_invalid_permissions(
    route,
    mocker,
    app_,
    client,
    api_user_active,
    service_one,
    mock_get_service_template,
    mock_get_template_statistics_for_template,
    fake_uuid,
):
    validate_route_permission(
        mocker,
        app_,
        "GET",
        403,
        url_for(
            route,
            service_id=service_one["id"],
            template_type="sms",
            template_id=fake_uuid,
        ),
        ["view_activity"],
        api_user_active,
        service_one,
    )


@pytest.mark.parametrize(
    "from_time, until_time, message",
    [
        (
            datetime(2000, 1, 1, 12, 0),
            datetime(2000, 1, 1, 12, 0, 59),
            "under a minute",
        ),
        (datetime(2000, 1, 1, 12, 0), datetime(2000, 1, 1, 12, 1), "1 minute"),
        (datetime(2000, 1, 1, 12, 0), datetime(2000, 1, 1, 12, 2, 35), "2 minutes"),
        (datetime(2000, 1, 1, 12, 0), datetime(2000, 1, 1, 12, 59), "59 minutes"),
        (datetime(2000, 1, 1, 12, 0), datetime(2000, 1, 1, 13, 0), "1 hour"),
        (datetime(2000, 1, 1, 12, 0), datetime(2000, 1, 1, 14, 0), "2 hours"),
        (datetime(2000, 1, 1, 12, 0), datetime(2000, 1, 2, 11, 59), "23 hours"),
        (datetime(2000, 1, 1, 12, 0), datetime(2000, 1, 2, 12, 0), "1 day"),
        (datetime(2000, 1, 1, 12, 0), datetime(2000, 1, 3, 14, 0), "2 days"),
    ],
)
def test_get_human_readable_delta(from_time, until_time, message):
    assert get_human_readable_delta(from_time, until_time) == message


def test_can_create_email_template_with_emoji(
    client_request,
    mock_create_service_template,
    mock_get_template_folders,
    mock_get_service_template_when_no_template_exists,
    mock_get_template_categories,
    mock_get_limit_stats,
    app_,
):
    page = client_request.post(
        ".add_service_template",
        service_id=SERVICE_ONE_ID,
        template_type="email",
        _data={
            "name": "new name",
            "subject": "Food incoming!",
            "template_content": "here's a burrito 🌯",
            "template_type": "email",
            "template_category_id": TESTING_TEMPLATE_CATEGORY,
            "service": SERVICE_ONE_ID,
            "process_type": None,
            "button_pressed": "save",
        },
        _follow_redirects=True,
    )
    assert mock_create_service_template.called is True

    flash_banner = page.select_one(".banner-default-with-tick").string.strip()
    assert flash_banner == "‘new name’ template saved"


# params


@pytest.mark.parametrize(
    "PRIORITY, IS_ADMIN",
    [
        (TC_PRIORITY_VALUE, False),
        (TemplateProcessTypes.BULK.value, True),
        (TemplateProcessTypes.NORMAL.value, True),
        (TemplateProcessTypes.PRIORITY.value, True),
    ],
)
def test_create_template_with_process_types(
    client_request,
    mock_create_service_template,
    mock_get_template_folders,
    mock_get_service_template_when_no_template_exists,
    mock_get_template_categories,
    mock_get_limit_stats,
    app_,
    mocker,
    platform_admin_user,
    PRIORITY,
    IS_ADMIN,
):
    if IS_ADMIN:
        client_request.login(platform_admin_user)

    page = client_request.post(
        ".add_service_template",
        service_id=SERVICE_ONE_ID,
        template_type="email",
        _data={
            "name": "new name",
            "subject": "Food incoming!",
            "template_content": "here's a burrito 🌯",
            "template_type": "email",
            "template_category_id": TESTING_TEMPLATE_CATEGORY,
            "service": SERVICE_ONE_ID,
            "process_type": PRIORITY,
            "button_pressed": "save",
        },
        _follow_redirects=True,
    )
    assert mock_create_service_template.called is True

    flash_banner = page.select_one(".banner-default-with-tick").string.strip()
    assert flash_banner == "‘new name’ template saved"


def test_should_not_create_sms_template_with_emoji(
    client_request, service_one, mock_create_service_template, mock_get_template_categories, app_
):
    page = client_request.post(
        ".add_service_template",
        service_id=SERVICE_ONE_ID,
        template_type="sms",
        _data={
            "name": "new name",
            "template_content": "here are some noodles 🍜",
            "template_type": "sms",
            "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
            "service": SERVICE_ONE_ID,
            "process_type": None,
        },
        _expected_status=200,
    )
    assert "You can’t use 🍜 in text messages." in page.text
    assert mock_create_service_template.called is False


def test_should_not_update_sms_template_with_emoji(
    client_request,
    mock_get_service_template,
    mock_update_service_template,
    mock_get_template_categories,
    fake_uuid,
):
    page = client_request.post(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "id": fake_uuid,
            "name": "new name",
            "template_content": "here's a burger 🍔",
            "service": SERVICE_ONE_ID,
            "template_type": "sms",
            "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
            "process_type": DEFAULT_PROCESS_TYPE,
        },
        _expected_status=200,
    )
    assert "You can’t use 🍔 in text messages." in page.text
    assert mock_update_service_template.called is False


def test_should_not_create_sms_template_with_api_key_prefix(
    client_request, mock_create_service_template, mock_get_template_categories, app_
):
    api_key_prefix = app_.config["API_KEY_PREFIX"]

    page = client_request.post(
        ".add_service_template",
        service_id=SERVICE_ONE_ID,
        template_type="sms",
        _data={
            "name": "new name",
            "template_content": f"Do not store this {api_key_prefix}abcd token",
            "template_type": "sms",
            "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
            "service": SERVICE_ONE_ID,
            "process_type": None,
        },
        _expected_status=200,
    )
    assert "You cannot store API keys in a template." in page.text
    assert mock_create_service_template.called is False


def test_should_not_update_email_template_with_api_key_prefix_in_subject_or_body(
    client_request,
    mock_get_service_template,
    mock_update_service_template,
    mock_get_template_categories,
    fake_uuid,
    app_,
):
    api_key_prefix = app_.config["API_KEY_PREFIX"]

    page = client_request.post(
        ".edit_service_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data={
            "id": fake_uuid,
            "name": "new name",
            "subject": f"{api_key_prefix}secret",
            "template_content": f"Body with {api_key_prefix}anothersecret",
            "service": SERVICE_ONE_ID,
            "template_type": "email",
            "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
            "process_type": DEFAULT_PROCESS_TYPE,
        },
        _expected_status=200,
    )
    assert "You cannot store API keys in a template." in page.text
    assert mock_update_service_template.called is False


def test_should_create_sms_template_without_downgrading_unicode_characters(
    client_request, mock_create_service_template, mock_get_template_categories, app_
):
    msg = "here:\tare some “fancy quotes” and non\u200bbreaking\u200bspaces"

    client_request.post(
        ".add_service_template",
        service_id=SERVICE_ONE_ID,
        template_type="sms",
        _data={
            "name": "new name",
            "template_content": msg,
            "data_rates_notice": "none",
            "template_type": "sms",
            "service": SERVICE_ONE_ID,
            "process_type": None,
            "template_category_id": TESTING_TEMPLATE_CATEGORY,
        },
        expected_status=302,
    )

    mock_create_service_template.assert_called_with(
        ANY,  # name
        ANY,  # type
        msg,  # content
        ANY,  # service_id
        ANY,  # subject
        ANY,  # process_type
        ANY,  # parent_folder_id
        ANY,  # template_category_id
        use_custom_unsubscribe_url=None,
    )


@pytest.mark.parametrize(
    "posted_notice, expected_content",
    [
        (None, "Hello"),
        ("en_fr", "Hello\n\nData rates apply. Frais de données s'appliquent."),
        ("fr_en", "Hello\n\nFrais de données s'appliquent. Data rates apply."),
        ("en", "Hello\n\nData rates apply."),
        ("fr", "Hello\n\nFrais de données s'appliquent."),
        ("none", "Hello"),
    ],
)
def test_create_sms_template_appends_data_rates_notice(
    client_request, mock_create_service_template, mock_get_template_categories, app_, posted_notice, expected_content
):
    data = {
        "name": "new name",
        "template_content": "Hello",
        "template_category_id": TESTING_TEMPLATE_CATEGORY,
    }
    if posted_notice:
        data["data_rates_notice"] = posted_notice

    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        client_request.post(
            ".add_service_template", service_id=SERVICE_ONE_ID, template_type="sms", _data=data, _expected_status=302
        )

    assert mock_create_service_template.call_args[0][2] == expected_content


def test_create_sms_template_requires_data_rates_notice_with_full_url(
    client_request, mock_create_service_template, mock_get_template_categories, app_
):
    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        page = client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="sms",
            _data={
                "name": "new name",
                "template_content": "Go to https://canada.ca",
                "data_rates_notice": "none",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
            },
            _expected_status=200,
        )

    assert "Add a data rates note when your message contains a link" in page.select_one("#data_rates_notice-error").text
    mock_create_service_template.assert_not_called()


@pytest.mark.parametrize(
    "content, expected_editor_content, expected_notice",
    [
        ("Hello\n\nData rates apply.", "Hello", "en"),
        ("Hello\n\nData rates apply. Frais de données s'appliquent.", "Hello", "en_fr"),
        ("Hello\n\nFrais de données s'appliquent. Data rates apply.", "Hello", "fr_en"),
        ("Hello ((name))", "Hello ((name))", "none"),
        ("Go to https://canada.ca", "Go to https://canada.ca", "none"),
    ],
)
def test_edit_sms_template_splits_data_rates_notice_from_content(
    client_request,
    mock_get_service_template,
    fake_uuid,
    app_,
    content,
    expected_editor_content,
    expected_notice,
):
    mock_get_service_template.side_effect = lambda *args, **kwargs: {
        "data": template_json(SERVICE_ONE_ID, fake_uuid, "Two week reminder", "sms", content, process_type=None)
    }

    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        page = client_request.get(".edit_service_template", service_id=SERVICE_ONE_ID, template_id=fake_uuid)

    assert page.select_one("input#template_content")["value"] == expected_editor_content
    assert page.select_one("#data_rates_notice option[selected]")["value"] == expected_notice
    assert "'sms', true);" in str(page)


def test_edit_sms_template_data_rates_notice_options_are_labelled_by_language(
    client_request, mock_get_service_template, fake_uuid, app_
):
    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        page = client_request.get(".edit_service_template", service_id=SERVICE_ONE_ID, template_id=fake_uuid)

    options = page.select("#data_rates_notice option")
    assert [(option["value"], normalize_spaces(option.text)) for option in options] == [
        ("en_fr", "Bilingual, English first: Data rates apply. Frais de données s'appliquent."),
        ("fr_en", "Bilingual, French first: Frais de données s'appliquent. Data rates apply."),
        ("en", "English: Data rates apply."),
        ("fr", "French: Frais de données s'appliquent."),
        ("none", "No data rates note"),
    ]
    assert [option.get("data-notice-text") for option in options] == [
        "Data rates apply. Frais de données s'appliquent.",
        "Frais de données s'appliquent. Data rates apply.",
        "Data rates apply.",
        "Frais de données s'appliquent.",
        "",
    ]


@pytest.mark.parametrize(
    "posted_notice, expected_error",
    [
        ("en", "Too many characters. The data rates note counts toward the limit."),
        ("none", "Too many characters"),
    ],
)
def test_create_sms_template_too_big_explains_data_rates_notice(
    client_request,
    mock_create_service_template_content_too_big,
    mock_get_template_categories,
    app_,
    posted_notice,
    expected_error,
):
    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        page = client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="sms",
            _data={
                "name": "new name",
                "template_content": "template content",
                "data_rates_notice": posted_notice,
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
            },
            _expected_status=200,
        )

    summary_errors = [normalize_spaces(item.text) for item in page.select("[data-testid=validation_summary] li")]
    assert summary_errors == [f"Text message: {expected_error}"]


# TODO: remove this test once FF_DATA_RATES_NOTICE is removed
def test_sms_template_data_rates_notice_disabled_REMOVE_FF(
    client_request, mock_create_service_template, mock_get_service_template, mock_get_template_categories, fake_uuid, app_
):
    content = "Go to https://canada.ca\n\nData rates apply."
    mock_get_service_template.side_effect = lambda *args, **kwargs: {
        "data": template_json(SERVICE_ONE_ID, fake_uuid, "Two week reminder", "sms", content, process_type=None)
    }

    with set_config(app_, "FF_DATA_RATES_NOTICE", False):
        page = client_request.get(".edit_service_template", service_id=SERVICE_ONE_ID, template_id=fake_uuid)
        client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="sms",
            _data={
                "name": "new name",
                "template_content": "Go to https://canada.ca",
                "data_rates_notice": "none",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
            },
            _expected_status=302,
        )

    assert page.select_one("#data_rates_notice") is None
    assert "'sms', false);" in str(page)
    assert page.select_one("input#template_content")["value"] == content
    assert mock_create_service_template.call_args[0][2] == "Go to https://canada.ca"


def test_create_sms_template_with_non_link_variable_shows_data_rates_confirmation(
    client_request, mock_create_service_template, mock_get_template_categories, app_
):
    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        page = client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="sms",
            _data={
                "name": "new name",
                "template_content": "Hello ((name)) and ((code))",
                "data_rates_notice": "none",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "button_pressed": "save",
            },
            _expected_status=200,
        )

    assert page.h1.string.strip() == "Confirm no links in variable"
    assert [el.text for el in page.select("p .placeholder")] == ["((name))", "((code))"]
    assert page.select_one("select#data_rates_notice option[selected]")["value"] == "none"
    assert page.select_one("select#data_rates_notice option[value='en']")["data-notice-text"] == "Data rates apply."
    preview = page.select_one("#data-rates-notice-preview .sms-message-wrapper")
    assert preview is not None
    assert "Hello ((name)) and ((code))" in normalize_spaces(preview.text)
    assert page.select_one("input[name=data_rates_confirmation_submitted]")["value"] == "true"
    mock_create_service_template.assert_not_called()


@pytest.mark.parametrize(
    "posted_notice, expected_content",
    [
        ("none", "Hello ((name))"),
        ("en", "Hello ((name))\n\nData rates apply."),
    ],
)
def test_create_sms_template_data_rates_confirmation_saves(
    client_request,
    mock_create_service_template,
    mock_get_template_categories,
    app_,
    posted_notice,
    expected_content,
):
    data = {
        "name": "new name",
        "template_content": "Hello ((name))",
        "template_category_id": TESTING_TEMPLATE_CATEGORY,
        "button_pressed": "save",
        "data_rates_confirmation_submitted": "true",
        "data_rates_notice": posted_notice,
    }
    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="sms",
            _data=data,
            _expected_status=302,
        )

    assert mock_create_service_template.call_args[0][2] == expected_content


def test_create_sms_template_with_variable_and_notice_skips_confirmation(
    client_request, mock_create_service_template, mock_get_template_categories, app_
):
    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="sms",
            _data={
                "name": "new name",
                "template_content": "Hello ((name))",
                "data_rates_notice": "en",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "button_pressed": "save",
            },
            _expected_status=302,
        )

    assert mock_create_service_template.call_args[0][2] == "Hello ((name))\n\nData rates apply."


def test_edit_sms_template_unchanged_variable_skips_data_rates_confirmation(
    client_request,
    mock_get_service_template,
    mock_update_service_template,
    mock_get_template_categories,
    fake_uuid,
    app_,
):
    mock_get_service_template.side_effect = lambda *args, **kwargs: {
        "data": template_json(SERVICE_ONE_ID, fake_uuid, "Reminder", "sms", "Hello ((name))")
    }

    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        client_request.post(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _data={
                "name": "Updated reminder",
                "template_content": "Hi ((name))",
                "data_rates_notice": "none",
                "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
                "button_pressed": "save",
            },
            _expected_status=302,
        )

    mock_update_service_template.assert_called_once()


def test_edit_sms_template_adding_variable_shows_data_rates_confirmation_after_breaking_change(
    client_request,
    mock_get_service_template,
    mock_update_service_template,
    mock_get_template_categories,
    fake_uuid,
    app_,
):
    mock_get_service_template.side_effect = lambda *args, **kwargs: {
        "data": template_json(SERVICE_ONE_ID, fake_uuid, "Reminder", "sms", "Hello ((name))")
    }

    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        page = client_request.post(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _data={
                "name": "Reminder",
                "template_content": "Hello ((name)) ((code))",
                "data_rates_notice": "none",
                "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
                "confirm": "true",
                "button_pressed": "save",
            },
            _expected_status=200,
        )

    assert page.h1.string.strip() == "Confirm no links in variable"
    assert [el.text for el in page.select("p .placeholder")] == ["((name))", "((code))"]
    assert page.select_one("input[name=confirm]")["value"] == "true"
    mock_update_service_template.assert_not_called()


def test_edit_sms_template_adding_link_variable_and_notice_saves_after_breaking_change(
    client_request,
    mock_get_service_template,
    mock_update_service_template,
    mock_get_template_categories,
    fake_uuid,
    app_,
):
    mock_get_service_template.side_effect = lambda *args, **kwargs: {
        "data": template_json(SERVICE_ONE_ID, fake_uuid, "Reminder", "sms", "Hello")
    }

    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        breaking_page = client_request.post(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _data={
                "name": "Reminder",
                "template_content": "Hello ((url))",
                "data_rates_notice": "en",
                "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
                "button_pressed": "save",
            },
            _expected_status=200,
        )

        assert breaking_page.h1.string.strip() == "Confirm changes"
        assert breaking_page.select_one("input[name=template_content]")["value"] == "Hello ((url))"
        assert breaking_page.select_one("input[name=data_rates_notice]")["value"] == "en"

        confirm_data = {
            inp["name"]: inp["value"]
            for inp in breaking_page.select("form input[type=hidden]")
            if inp.get("name") and inp["name"] != "csrf_token"
        }
        client_request.post(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _data=confirm_data,
            _expected_status=302,
        )

    assert mock_update_service_template.call_args[0][3] == "Hello ((url))\n\nData rates apply."


def test_edit_sms_template_removing_notice_with_variable_shows_data_rates_confirmation(
    client_request,
    mock_get_service_template,
    mock_update_service_template,
    mock_get_template_categories,
    fake_uuid,
    app_,
):
    mock_get_service_template.side_effect = lambda *args, **kwargs: {
        "data": template_json(SERVICE_ONE_ID, fake_uuid, "Reminder", "sms", "Hello ((name))\n\nData rates apply.")
    }

    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        page = client_request.post(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _data={
                "name": "Reminder",
                "template_content": "Hello ((name))",
                "data_rates_notice": "none",
                "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
                "button_pressed": "save",
            },
            _expected_status=200,
        )

    assert page.h1.string.strip() == "Confirm no links in variable"
    assert [el.text for el in page.select("p .placeholder")] == ["((name))"]
    mock_update_service_template.assert_not_called()


def test_preview_sms_template_with_variable_confirms_only_on_save(
    client_request,
    mock_create_service_template,
    mock_get_template_categories,
    mocker,
    app_,
):
    stored_preview = {}

    def fake_set_preview(data, service_id, template_id=None):
        stored_preview[(service_id, template_id)] = data

    def fake_get_preview(service_id, template_id=None):
        return dict(stored_preview.get((service_id, template_id), {}))

    mocker.patch("app.main.views.templates.set_preview_data", side_effect=fake_set_preview)
    mocker.patch("app.main.views.templates.get_preview_data", side_effect=fake_get_preview)

    # TODO: remove set_config once FF_DATA_RATES_NOTICE is removed
    with set_config(app_, "FF_DATA_RATES_NOTICE", True):
        # Clicking Preview skips confirmation and redirects to preview page
        client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="sms",
            _data={
                "name": "new name",
                "template_content": "Hello ((name))",
                "data_rates_notice": "none",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "button_pressed": "preview",
            },
            _expected_status=302,
            _expected_redirect=url_for("main.preview_template", service_id=SERVICE_ONE_ID),
        )

        # Clicking Save on Preview shows confirmation page
        page = client_request.post(
            ".preview_template",
            service_id=SERVICE_ONE_ID,
            _data={"button_pressed": "save"},
            _expected_status=200,
        )
        assert page.h1.string.strip() == "Confirm no links in variable"
        assert [el.text for el in page.select("p .placeholder")] == ["((name))"]
        mock_create_service_template.assert_not_called()

        # Selecting a data rates note on confirmation page appends it and saves
        client_request.post(
            ".preview_template",
            service_id=SERVICE_ONE_ID,
            _data={
                "button_pressed": "save",
                "data_rates_confirmation_submitted": "true",
                "data_rates_notice": "fr",
            },
            _expected_status=302,
        )

    assert mock_create_service_template.call_args[0][2] == "Hello ((name))\n\nFrais de données s'appliquent."


# TODO: remove this test once FF_DATA_RATES_NOTICE is removed
def test_create_sms_template_with_variable_confirmation_disabled_REMOVE_FF(
    client_request, mock_create_service_template, mock_get_template_categories, app_
):
    with set_config(app_, "FF_DATA_RATES_NOTICE", False):
        client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="sms",
            _data={
                "name": "new name",
                "template_content": "Hello ((name))",
                "data_rates_notice": "none",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "button_pressed": "save",
            },
            _expected_status=302,
        )

    assert mock_create_service_template.call_args[0][2] == "Hello ((name))"


def test_should_show_message_before_redacting_template(
    client_request,
    mock_get_service_template,
    mock_get_limit_stats,
    service_one,
    fake_uuid,
):
    current_user.verified_phonenumber = True
    page = client_request.get(
        "main.redact_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )

    assert ("Are you sure you want to redact personalised variable content?") in page.select(".banner-dangerous")[0].text

    form = page.select(".banner-dangerous form")[0]

    assert "action" not in form
    assert form["method"] == "post"


def test_should_show_redact_template(
    client_request,
    mock_get_service_template,
    mock_get_template_folders,
    mock_redact_template,
    mock_get_limit_stats,
    single_letter_contact_block,
    service_one,
    fake_uuid,
):
    current_user.verified_phonenumber = True
    page = client_request.post(
        "main.redact_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _follow_redirects=True,
    )

    assert normalize_spaces(page.select(".banner-default-with-tick")[0].text) == (
        "Personalised content will be hidden for messages sent with this template"
    )

    mock_redact_template.assert_called_once_with(SERVICE_ONE_ID, fake_uuid)


def test_should_show_hint_once_template_redacted(
    client_request,
    mocker,
    service_one,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
):
    current_user.verified_phonenumber = True
    template = create_template(redact_personalisation=True)
    mocker.patch("app.service_api_client.get_service_template", return_value=template)

    page = client_request.get(
        "main.view_template",
        service_id=SERVICE_ONE_ID,
        template_id=template["data"]["id"],
        _test_page_title=False,
    )

    assert page.select(".hint")[0].text.strip() == "Recipients' information will be redacted from system"


def test_set_template_sender(
    client_request,
    fake_uuid,
    mock_update_service_template_sender,
    mock_get_service_letter_template,
    single_letter_contact_block,
):
    data = {
        "sender": "1234",
    }

    client_request.post(
        "main.set_template_sender",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _data=data,
    )

    mock_update_service_template_sender.assert_called_once_with(
        SERVICE_ONE_ID,
        fake_uuid,
        "1234",
    )


@pytest.mark.parametrize(
    "data",
    [
        [],
        [create_letter_contact_block()],
    ],
)
def test_add_sender_link_only_appears_on_services_with_no_senders(
    client_request,
    fake_uuid,
    mocker,
    data,
    mock_get_service_letter_template,
    no_letter_contact_blocks,
):
    mocker.patch("app.service_api_client.get_letter_contacts", return_value=data)

    page = client_request.get(
        "main.set_template_sender",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
    )

    assert page.select_one(".md\\:w-3\\/4 form > a")["href"] == url_for(
        "main.service_add_letter_contact",
        service_id=SERVICE_ONE_ID,
        from_template=fake_uuid,
    )


@pytest.mark.parametrize(
    "template_data",
    [
        create_email_template(),
        create_sms_template(),
    ],
)
def test_add_recipients_redirects_many_recipients(template_data, client_request, mocker):
    mocker.patch("app.service_api_client.get_service_template", return_value=template_data)

    template_id = fake_uuid

    client_request.post(
        "main.add_recipients",
        service_id=SERVICE_ONE_ID,
        template_id=template_id,
        _data={
            "what_type": "many_recipients",
        },
        _expected_status=302,
        _expected_redirect=url_for(
            ".send_messages",
            service_id=SERVICE_ONE_ID,
            template_id=template_id,
        ),
    )


@pytest.mark.parametrize(
    "template_type, template_data",
    [
        ("email", create_email_template()),
        ("sms", create_sms_template()),
    ],
)
def test_add_recipients_redirects_one_recipient(template_type, template_data, client_request, fake_uuid, mocker):
    mocker.patch("app.service_api_client.get_service_template", return_value=template_data)

    template_id = fake_uuid
    with client_request.session_transaction() as session:
        session["placeholders"] = {}
    recipient = "test@cds-snc.ca" if template_type == "email" else "6135555555"

    client_request.post(
        "main.add_recipients",
        service_id=SERVICE_ONE_ID,
        template_id=template_id,
        _data={"what_type": "one_recipient", "placeholder_value": recipient},
        _expected_status=302,
        _expected_redirect=url_for(
            ".send_one_off_step",
            service_id=SERVICE_ONE_ID,
            template_id=template_id,
            step_index=1,
        ),
    )


def test_template_should_show_email_address_in_correct_language(
    client_request,
    mock_get_service_email_template,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
):
    # check english
    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )
    assert "adresse courriel" not in page.text
    assert "email address" in page.text

    # check french
    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
        lang="fr",  # open the page in french
    )
    assert "email address" not in page.text
    assert "adresse courriel" in page.text


def test_template_should_show_phone_number_in_correct_language(
    client_request,
    mock_get_service_template,
    mock_get_template_folders,
    mock_get_limit_stats,
    fake_uuid,
):
    current_user.verified_phonenumber = True
    # check english
    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )
    assert "numéro de téléphone" not in page.text
    assert "phone number" in page.text

    # check french
    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
        lang="fr",  # open the page in french
    )
    assert "phone number" not in page.text
    assert "numéro de téléphone" in page.text


def test_should_hide_category_name_from_template_list_if_marked_hidden(
    client_request,
    mock_get_template_folders,
    mock_get_more_service_templates_than_can_fit_onscreen,
):
    current_user.verified_phonenumber = True
    page = client_request.get(
        "main.choose_template",
        service_id=SERVICE_ONE_ID,
    )

    # assert that "HIDDEN_CATEGORY" is not found anywhere in the page using beautifulsoup
    assert "HIDDEN_CATEGORY" not in page.text
    assert not page.find(text="HIDDEN_CATEGORY")


class TestAnnualLimits:
    @pytest.mark.parametrize(
        "remaining_daily, remaining_annual, buttons_shown",
        [
            (10, 100, True),  # Within both limits
            (0, 100, True),  # Exceeds daily limit, can still schedule for a later day
            (10, 0, False),  # Exceeds annual limit
            (0, 0, False),  # Exceeds both limits
            (1, 1, True),  # Exactly at both limits
        ],
    )
    def test_should_hide_send_buttons_when_appropriate(
        self,
        client_request,
        mock_get_service_template,
        mock_get_template_folders,
        mock_notification_counts_client,
        fake_uuid,
        remaining_daily,
        remaining_annual,
        buttons_shown,
        app_,
    ):
        current_user.verified_phonenumber = True
        mock_notification_counts_client.get_limit_stats.return_value = {
            "email": {
                "annual": {
                    "limit": 1,  # doesn't matter for our test
                    "sent": 1,  # doesn't matter for our test
                    "remaining": remaining_annual,  # The number of email notifications remaining this year
                },
                "daily": {
                    "limit": 1,  # doesn't matter for our test
                    "sent": 1,  # doesn't matter for our test
                    "remaining": remaining_daily,  # The number of email notifications remaining today
                },
            },
            "sms": {
                "annual": {
                    "limit": 1,  # doesn't matter for our test
                    "sent": 1,  # doesn't matter for our test
                    "remaining": remaining_annual,  # The number of email notifications remaining this year
                },
                "daily": {
                    "limit": 1,  # doesn't matter for our test
                    "sent": 1,  # doesn't matter for our test
                    "remaining": remaining_daily,  # The number of email notifications remaining today
                },
            },
        }

        page = client_request.get(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _test_page_title=False,
        )
        if buttons_shown:
            assert page.find(attrs={"data-testid": "send-buttons"}) is not None
        else:
            assert page.find(attrs={"data-testid": "send-buttons"}) is None

    @pytest.mark.parametrize(
        "remaining_daily, remaining_annual, daily_limit, buttons_shown",
        [
            (3, 100, 1000, True),  # Daily remaining >= fragment_count (3), buttons shown
            (2, 100, 1000, True),  # Daily remaining < fragment_count (3), can still schedule for a later day
            (1, 100, 1000, True),  # Daily remaining < fragment_count (3), can still schedule for a later day
            (0, 100, 1000, True),  # Daily remaining = 0, can still schedule for a later day
            (100, 3, 1000, True),  # Annual remaining >= fragment_count (3), buttons shown
            (100, 2, 1000, False),  # Annual remaining < fragment_count (3), buttons hidden
            (100, 0, 1000, False),  # Annual remaining = 0, buttons hidden
            (2, 2, 1000, False),  # Both below fragment_count, buttons hidden
            (2, 100, 2, False),  # Daily limit < fragment_count (3), can never be sent, buttons hidden
            (0, 100, 2, False),  # Daily limit < fragment_count (3), can never be sent, buttons hidden
            (3, 100, 3, True),  # Daily limit = fragment_count (3), buttons shown
        ],
    )
    def test_should_hide_send_buttons_when_remaining_below_fragment_count(
        self,
        client_request,
        mock_get_template_folders,
        mock_notification_counts_client,
        fake_uuid,
        remaining_daily,
        remaining_annual,
        daily_limit,
        buttons_shown,
        mocker,
    ):
        """For SMS templates, the send buttons should be hidden if remaining annual billable units, or the whole
        daily limit, are less than the template's fragment count."""
        # Create a long SMS template that will produce 3 fragments
        long_content = "A" * 400  # 400 chars → 3 SMS fragments
        mocker.patch(
            "app.service_api_client.get_service_template",
            return_value={
                "data": template_json(
                    SERVICE_ONE_ID,
                    fake_uuid,
                    name="Long SMS",
                    type_="sms",
                    content=long_content,
                )
            },
        )
        mocker.patch(
            "app.template_category_api_client.get_all_template_categories",
            return_value=[],
        )

        current_user.verified_phonenumber = True
        mock_notification_counts_client.get_limit_stats.return_value = {
            "email": {
                "annual": {"limit": 1000, "sent": 0, "remaining": remaining_annual},
                "daily": {"limit": 1000, "sent": 0, "remaining": remaining_daily},
            },
            "sms": {
                "annual": {"limit": 1000, "sent": 0, "remaining": remaining_annual},
                "daily": {"limit": daily_limit, "sent": 0, "remaining": remaining_daily},
            },
        }

        page = client_request.get(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _test_page_title=False,
        )
        if buttons_shown:
            assert page.find(attrs={"data-testid": "send-buttons"}) is not None
        else:
            assert page.find(attrs={"data-testid": "send-buttons"}) is None

    @freeze_time("2024-01-15 12:00:00")  # EST: UTC midnight = 7PM ET
    @pytest.mark.parametrize(
        "remaining_daily, remaining_annual, expected_heading",
        [
            # Daily remaining > 0 but < fragment_count → fragment-specific heading
            (
                2,
                100,
                "This message exceeds your daily limit. You can shorten the message or schedule more messages to send later.",
            ),
            (
                1,
                100,
                "This message exceeds your daily limit. You can shorten the message or schedule more messages to send later.",
            ),
            # Daily remaining = 0 (true zero) → standard paused heading (EST: 7PM)
            (0, 100, "Sending paused until 7PM ET. You can schedule more messages to send later."),
            # Annual remaining > 0 but < fragment_count → fragment-specific heading
            (100, 2, "This message exceeds your annual limit."),
            (100, 1, "This message exceeds your annual limit."),
            # Annual remaining = 0 (true zero) → standard paused heading
            (100, 0, "Sending paused until annual limit resets"),
            # Both remaining > 0 but < fragment_count → annual takes precedence
            (2, 2, "This message exceeds your annual limit."),
            # Daily = 0 (true zero), annual > 0 but < fragment_count → annual fragment-specific heading
            (0, 2, "This message exceeds your annual limit."),
        ],
    )
    def test_heading_text_when_remaining_below_fragment_count(
        self,
        client_request,
        mock_get_template_folders,
        mock_notification_counts_client,
        fake_uuid,
        remaining_daily,
        remaining_annual,
        expected_heading,
        mocker,
    ):
        """When remaining billable units are less than the
        template's fragment count, the heading should indicate the message is too long rather
        than saying sending is paused."""
        # Create a long SMS template that will produce 3 fragments
        long_content = "A" * 400
        mocker.patch(
            "app.service_api_client.get_service_template",
            return_value={
                "data": template_json(
                    SERVICE_ONE_ID,
                    fake_uuid,
                    name="Long SMS",
                    type_="sms",
                    content=long_content,
                )
            },
        )
        mocker.patch(
            "app.template_category_api_client.get_all_template_categories",
            return_value=[],
        )

        current_user.verified_phonenumber = True
        mock_notification_counts_client.get_limit_stats.return_value = {
            "email": {
                "annual": {"limit": 1000, "sent": 0, "remaining": remaining_annual},
                "daily": {"limit": 1000, "sent": 0, "remaining": remaining_daily},
            },
            "sms": {
                "annual": {"limit": 1000, "sent": 0, "remaining": remaining_annual},
                "daily": {"limit": 1000, "sent": 0, "remaining": remaining_daily},
            },
        }

        page = client_request.get(
            ".view_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _test_page_title=False,
        )

        heading = page.select_one("h2.heading-medium")
        assert heading is not None
        assert normalize_spaces(heading.text) == expected_heading


@freeze_time("2024-07-15 12:00:00")  # EDT: UTC midnight = 8PM ET
def test_heading_text_daily_limit_paused_during_edt(
    client_request,
    mock_get_template_folders,
    mock_notification_counts_client,
    fake_uuid,
    mocker,
):
    """When in EDT (summer), the daily limit reset time should show 8PM instead of 7PM."""
    long_content = "A" * 400
    mocker.patch(
        "app.service_api_client.get_service_template",
        return_value={
            "data": template_json(
                SERVICE_ONE_ID,
                fake_uuid,
                name="Long SMS",
                type_="sms",
                content=long_content,
            )
        },
    )
    mocker.patch(
        "app.template_category_api_client.get_all_template_categories",
        return_value=[],
    )

    current_user.verified_phonenumber = True
    mock_notification_counts_client.get_limit_stats.return_value = {
        "email": {
            "annual": {"limit": 1000, "sent": 0, "remaining": 100},
            "daily": {"limit": 1000, "sent": 0, "remaining": 0},
        },
        "sms": {
            "annual": {"limit": 1000, "sent": 0, "remaining": 100},
            "daily": {"limit": 1000, "sent": 0, "remaining": 0},
        },
    }

    page = client_request.get(
        ".view_template",
        service_id=SERVICE_ONE_ID,
        template_id=fake_uuid,
        _test_page_title=False,
    )

    heading = page.select_one("h2.heading-medium")
    assert heading is not None
    assert normalize_spaces(heading.text) == "Sending paused until 8PM ET. You can schedule more messages to send later."

    def test_fragment_count_shows_plain_text_when_no_placeholders(
        self,
        client_request,
        mock_get_template_folders,
        mock_notification_counts_client,
        fake_uuid,
        mocker,
    ):
        """When the template has no placeholders,
        the fragment count should display as plain 'X text messages.'"""
        mocker.patch(
            "app.service_api_client.get_service_template",
            return_value={
                "data": template_json(
                    SERVICE_ONE_ID,
                    fake_uuid,
                    name="Plain SMS",
                    type_="sms",
                    content="A" * 400,  # 3 fragments, no placeholders
                )
            },
        )
        mocker.patch("app.template_category_api_client.get_all_template_categories", return_value=[])
        current_user.verified_phonenumber = True
        mock_notification_counts_client.get_limit_stats.return_value = {
            "email": {
                "annual": {"limit": 1000, "sent": 0, "remaining": 1000},
                "daily": {"limit": 1000, "sent": 0, "remaining": 1000},
            },
            "sms": {
                "annual": {"limit": 1000, "sent": 0, "remaining": 1000},
                "daily": {"limit": 1000, "sent": 0, "remaining": 1000},
            },
        }

        page = client_request.get(".view_template", service_id=SERVICE_ONE_ID, template_id=fake_uuid, _test_page_title=False)

        fragment_count_el = page.find(attrs={"data-testid": "fragment-count"})
        assert fragment_count_el is not None
        text = normalize_spaces(fragment_count_el.text)
        assert text == "Total: 3 text message parts."
        assert "Estimate" not in text

    def test_fragment_count_shows_estimate_text_when_placeholders_present(
        self,
        client_request,
        mock_get_template_folders,
        mock_notification_counts_client,
        fake_uuid,
        mocker,
    ):
        """When the template has personalisation variables,
        the fragment count should display as 'Estimate: X text messages. Custom content may increase length.'"""
        mocker.patch(
            "app.service_api_client.get_service_template",
            return_value={
                "data": template_json(
                    SERVICE_ONE_ID,
                    fake_uuid,
                    name="Personalised SMS",
                    type_="sms",
                    content="Hello ((name)), " + "A" * 390,  # placeholder + length for 3 fragments
                )
            },
        )
        mocker.patch("app.template_category_api_client.get_all_template_categories", return_value=[])
        current_user.verified_phonenumber = True
        mock_notification_counts_client.get_limit_stats.return_value = {
            "email": {
                "annual": {"limit": 1000, "sent": 0, "remaining": 1000},
                "daily": {"limit": 1000, "sent": 0, "remaining": 1000},
            },
            "sms": {
                "annual": {"limit": 1000, "sent": 0, "remaining": 1000},
                "daily": {"limit": 1000, "sent": 0, "remaining": 1000},
            },
        }

        page = client_request.get(".view_template", service_id=SERVICE_ONE_ID, template_id=fake_uuid, _test_page_title=False)

        fragment_count_el = page.find(attrs={"data-testid": "fragment-count"})
        assert fragment_count_el is not None
        text = normalize_spaces(fragment_count_el.text)
        assert "Estimate:" in text
        assert "Variables may increase number of messages" in text


class TestViewSampleLibrary:
    @pytest.fixture
    def mock_sample_templates(self):
        """Mock sample templates data"""
        return [
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "notification_type": "email",
                "template_name": {"en": "Welcome Email", "fr": "Courriel de bienvenue"},
                "template_category": {"en": "Authentication", "fr": "Authentification"},
                "content": "Welcome to our service!",
                "subject": "Welcome",
                "pinned": False,
            },
            {
                "id": "22222222-2222-2222-2222-222222222222",
                "notification_type": "sms",
                "template_name": {"en": "SMS Reminder", "fr": "Rappel SMS"},
                "template_category": {"en": "Reminder", "fr": "Rappel"},
                "content": "Your appointment is tomorrow",
                "pinned": False,
            },
        ]

    def test_shows_sample_templates_when_feature_flag_enabled(self, client_request, mock_sample_templates, mocker, app_):
        """Should display sample templates when feature flag is enabled"""
        clear_sample_template_cache()
        mocker.patch("app.sample_template_utils.get_sample_templates", return_value=mock_sample_templates)

        page = client_request.get(
            "main.view_sample_library",
            service_id=SERVICE_ONE_ID,
            _test_page_title=False,
        )

        assert normalize_spaces(page.select_one("h1").text) == "GC Notify sample library"
        # Check the actual title is being set correctly - may be different due to translation context
        title_text = normalize_spaces(page.select_one("title").text)
        assert "GC Notify sample library" in title_text or title_text.endswith("– Notify")

        # Check that sample templates are displayed
        table = page.select_one('[data-testid="sample-templates-table"]')
        assert table is not None

        # Should show only email templates by default (filtered)
        template_links = table.select("a")
        assert len(template_links) == 1

        # Check template names are displayed - only email template shown
        assert "Welcome Email" in template_links[0].text

        # Check notification type icons/text are displayed for the email template
        notification_types = page.select("[data-testid='sample_library_icon']")
        assert len(notification_types) == 1

    def test_shows_empty_state_when_no_sample_templates(self, client_request, mocker, app_):
        """Should show empty state when no sample templates exist"""
        clear_sample_template_cache()
        mocker.patch("app.sample_template_utils.get_sample_templates", return_value=[])

        page = client_request.get(
            "main.view_sample_library",
            service_id=SERVICE_ONE_ID,
            _test_page_title=False,
        )

        assert normalize_spaces(page.select_one("h1").text) == "GC Notify sample library"

        # Should show empty state message
        assert "No sample templates available." in page.text

        # Should not show the table
        table = page.select_one('[data-testid="sample-templates-table"]')
        assert table is None

    def test_shows_french_template_names_when_french_locale(self, client_request, mock_sample_templates, mocker, app_):
        """Should display French template names when user language is French"""
        clear_sample_template_cache()
        mocker.patch("app.sample_template_utils.get_sample_templates", return_value=mock_sample_templates)
        # Mock French session
        with client_request.session_transaction() as session:
            session["userlang"] = "fr"

        page = client_request.get(
            "main.view_sample_library",
            service_id=SERVICE_ONE_ID,
            _test_page_title=False,
        )

        # Should show French template names - only email template by default
        table = page.select_one('[data-testid="sample-templates-table"]')
        template_links = table.select("a")

        assert "Courriel de bienvenue" in template_links[0].text

    def test_template_links_have_correct_urls(self, client_request, mock_sample_templates, mocker, app_):
        """Should have correct URLs for template links"""
        clear_sample_template_cache()
        mocker.patch("app.sample_template_utils.get_sample_templates", return_value=mock_sample_templates)

        page = client_request.get(
            "main.view_sample_library",
            service_id=SERVICE_ONE_ID,
            _test_page_title=False,
        )

        template_links = page.select('[data-testid="sample-templates-table"] a')

        # Check first template link - only email template shown by default
        expected_url_1 = url_for(
            "main.view_sample_template", service_id=SERVICE_ONE_ID, template_id="11111111-1111-1111-1111-111111111111"
        )
        assert template_links[0]["href"] == expected_url_1

    @pytest.mark.parametrize(
        "notification_type,expected_icon",
        [
            ("email", "fa-paper-plane"),
            ("sms", "fa-message"),
        ],
    )
    def test_shows_correct_notification_type_icons(
        self, client_request, mock_sample_templates, mocker, notification_type, expected_icon, app_
    ):
        """Should show correct icons for different notification types"""
        clear_sample_template_cache()
        mocker.patch("app.sample_template_utils.get_sample_templates", return_value=mock_sample_templates)

        # Set appropriate filter to show the notification type we want to test
        type_param = "sms" if notification_type == "sms" else None
        page = client_request.get(
            "main.view_sample_library",
            service_id=SERVICE_ONE_ID,
            type=type_param,
            _test_page_title=False,
        )

        # Check for the correct icon class
        icon = page.select_one(f".{expected_icon}")
        assert icon is not None

    def test_pill_menu_filters_email_templates_by_default(self, client_request, mock_sample_templates, mocker, app_):
        """Should filter and show only email templates by default"""
        clear_sample_template_cache()
        mocker.patch("app.sample_template_utils.get_sample_templates", return_value=mock_sample_templates)
        page = client_request.get(
            "main.view_sample_library",
            service_id=SERVICE_ONE_ID,
            _test_page_title=False,
        )

        # Should show only email templates by default
        table = page.select_one('[data-testid="sample-templates-table"]')
        template_links = table.select("a")
        assert len(template_links) == 1
        assert "Welcome Email" in template_links[0].text
        assert "SMS Reminder" not in page.text

        # Check pill menu is present and has correct number of options
        pill_nav = page.select_one("nav.pill")
        assert pill_nav is not None
        pill_links = pill_nav.select("a")
        assert len(pill_links) == 2

        # Email pill should be selected (has pill-selected-item class)
        email_pill = pill_nav.select_one('a[href*="type=email"]')
        assert email_pill is not None
        assert "pill-selected-item" in email_pill.get("class", [])

        # SMS pill should be unselected
        sms_pill = pill_nav.select_one('a[href*="type=sms"]')
        assert sms_pill is not None
        assert "pill-unselected-item" in sms_pill.get("class", [])

    def test_pill_menu_filters_sms_templates_when_type_param_is_sms(self, client_request, mock_sample_templates, mocker, app_):
        """Should filter and show only SMS templates when ?type=sms query param is provided"""
        clear_sample_template_cache()
        mocker.patch("app.sample_template_utils.get_sample_templates", return_value=mock_sample_templates)
        page = client_request.get(
            "main.view_sample_library",
            service_id=SERVICE_ONE_ID,
            type="sms",
            _test_page_title=False,
        )

        # Should show only SMS templates
        table = page.select_one('[data-testid="sample-templates-table"]')
        template_links = table.select("a")
        assert len(template_links) == 1
        assert "SMS Reminder" in template_links[0].text
        assert "Welcome Email" not in page.text

        # Check pill menu state - SMS should be selected
        pill_nav = page.select_one("nav.pill")
        assert pill_nav is not None

        # SMS pill should be selected
        sms_pill = pill_nav.select_one('a[href*="type=sms"]')
        assert sms_pill is not None
        assert "pill-selected-item" in sms_pill.get("class", [])

        # Email pill should be unselected
        email_pill = pill_nav.select_one('a[href*="type=email"]')
        assert email_pill is not None
        assert "pill-unselected-item" in email_pill.get("class", [])

    def test_pinned_templates_appear_first_in_list(self, client_request, mock_sample_templates, mocker, app_):
        """Should display pinned templates first in the list, followed by unpinned templates sorted by name"""
        # Modify the fixture data to test pinning functionality
        mock_templates = mock_sample_templates.copy()
        mock_templates.extend(
            [
                {
                    "id": "33333333-3333-3333-3333-333333333333",
                    "notification_type": "email",
                    "template_name": {"en": "A First Template", "fr": "A Premier modèle"},
                    "template_category": {"en": "Other", "fr": "Autre"},
                    "content": "This should be second",
                    "subject": "First",
                    "pinned": False,
                },
                {
                    "id": "44444444-4444-4444-4444-444444444444",
                    "notification_type": "email",
                    "template_name": {"en": "Z Last Pinned Template", "fr": "Z Dernier modèle épinglé"},
                    "template_category": {"en": "Important", "fr": "Important"},
                    "content": "This should be first because it's pinned",
                    "subject": "Pinned",
                    "pinned": True,
                },
            ]
        )

        clear_sample_template_cache()
        mocker.patch("app.sample_template_utils.get_sample_templates", return_value=mock_templates)
        page = client_request.get(
            "main.view_sample_library",
            service_id=SERVICE_ONE_ID,
            _test_page_title=False,
        )

        # Get all template links in order (only email templates shown by default)
        table = page.select_one('[data-testid="sample-templates-table"]')
        template_links = table.select("a")
        assert len(template_links) == 3  # 3 email templates total

        # Check order: pinned first, then alphabetical by name
        template_names = [link.text.strip() for link in template_links]
        expected_order = ["Z Last Pinned Template", "A First Template", "Welcome Email"]
        assert template_names == expected_order

        # Check that the pinned template has the pin icon
        first_row = table.select("tbody tr")[0]
        pin_icon = first_row.select_one(".fa-thumbtack")
        assert pin_icon is not None, "Pinned template should have a pin icon"

        # Check that unpinned templates don't have pin icons
        for i in range(1, 3):
            row = table.select("tbody tr")[i]
            pin_icon = row.select_one(".fa-thumbtack")
            assert pin_icon is None, f"Unpinned template at position {i} should not have a pin icon"


class TestViewSampleTemplate:
    def test_404_for_unknown_sample_template(
        self, client_request, app_, mock_create_temporary_sample_template, mock_get_template_categories
    ):
        unknown_id = "ffffffff-ffff-ffff-ffff-ffffffffffff"
        client_request.get(
            "main.view_sample_template",
            service_id=SERVICE_ONE_ID,
            template_id=unknown_id,
            _expected_status=404,
            _test_page_title=False,
        )

    def test_displays_sample_email_template(
        self, client_request, sample_email_id, app_, mock_create_temporary_sample_template, mock_get_template_categories
    ):
        page = client_request.get(
            "main.view_sample_template",
            service_id=SERVICE_ONE_ID,
            template_id=sample_email_id,
            _test_page_title=False,
        )
        assert page.select_one("h1").text.strip() == "Sample template\nAccount Verification"
        assert "Click the link to verify your account" in page.text
        assert "Verify your account" in page.text
        assert "Edit" in page.text or "Create" in page.text


class TestCreateFromSampleTemplate:
    def test_get_prefills_email_sample(
        self, client_request, sample_email_id, app_, mock_create_temporary_sample_template, mock_get_template_categories
    ):
        page = client_request.get(
            "main.create_from_sample_template",
            service_id=SERVICE_ONE_ID,
            template_type="email",
            template_id=sample_email_id,
            _test_page_title=False,
        )
        assert "Edit Account Verification" in page.text

    def test_get_prefills_sms_sample(
        self, client_request, sample_sms_id, app_, mock_create_temporary_sample_template, mock_get_template_categories
    ):
        page = client_request.get(
            "main.create_from_sample_template",
            service_id=SERVICE_ONE_ID,
            template_type="sms",
            template_id=sample_sms_id,
            _test_page_title=False,
        )
        assert "Edit Two-Factor Code" in page.text

    def test_preview_email_flow_sets_preview_and_redirects(
        self, client_request, sample_email_id, app_, mock_create_temporary_sample_template, mocker, mock_get_template_categories
    ):
        mocked_set_preview = mocker.patch("app.main.views.templates.set_preview_data")
        client_request.post(
            "main.create_from_sample_template",
            service_id=SERVICE_ONE_ID,
            template_type="email",
            template_id=sample_email_id,
            _data={
                "name": "Account Verification",
                "subject": "Verify your account",
                "template_content": "Click the link to verify your account: ((link))",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "process_type": TC_PRIORITY_VALUE,
                "text_direction_rtl": False,
                "button_pressed": "preview",
            },
            _expected_status=302,
            _expected_redirect=url_for(
                "main.preview_template_sample", service_id=SERVICE_ONE_ID, sample_template_id=sample_email_id
            ),
        )
        assert mocked_set_preview.call_count == 1
        payload = mocked_set_preview.call_args[0][0]
        assert payload["name"] == "Account Verification"
        assert payload["template_type"] == "email"
        assert payload["from_page"] == "view_sample_template"

    def test_save_email_flow_creates_and_redirects(
        self, client_request, sample_email_id, app_, mock_create_temporary_sample_template, mocker, mock_get_template_categories
    ):
        mocked_create = mocker.patch(
            "app.main.views.templates.service_api_client.create_service_template",
            return_value={"data": {"id": "new-template-id"}},
        )
        client_request.post(
            "main.create_from_sample_template",
            service_id=SERVICE_ONE_ID,
            template_type="email",
            template_id=sample_email_id,
            _data={
                "name": "Account Verification",
                "subject": "Verify your account",
                "template_content": "Click the link to verify your account: ((link))",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "process_type": TC_PRIORITY_VALUE,
                "text_direction_rtl": False,
                "button_pressed": "save",
            },
            _expected_status=302,
            _expected_redirect=url_for(
                "main.view_template", service_id=SERVICE_ONE_ID, template_id="new-template-id", source="ga_sample_template"
            ),
        )
        mocked_create.assert_called_once()

    def test_preview_sms_flow_sets_preview_and_redirects(
        self, client_request, sample_sms_id, app_, mock_create_temporary_sample_template, mocker, mock_get_template_categories
    ):
        mocked_set_preview = mocker.patch("app.main.views.templates.set_preview_data")
        client_request.post(
            "main.create_from_sample_template",
            service_id=SERVICE_ONE_ID,
            template_type="sms",
            template_id=sample_sms_id,
            _data={
                "name": "Two-Factor Code",
                "template_content": "Your code is ((code))",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "process_type": TC_PRIORITY_VALUE,
                "text_direction_rtl": False,
                "button_pressed": "preview",
            },
            _expected_status=302,
            _expected_redirect=url_for(
                "main.preview_template_sample", service_id=SERVICE_ONE_ID, sample_template_id=sample_sms_id
            ),
        )
        payload = mocked_set_preview.call_args[0][0]
        assert payload["template_type"] == "sms"
        assert payload["subject"] is None

    def test_404_for_unknown_sample_id(
        self, client_request, app_, mock_create_temporary_sample_template, mock_get_template_categories
    ):
        client_request.get(
            "main.create_from_sample_template",
            service_id=SERVICE_ONE_ID,
            template_type="email",
            template_id="ffffffff-ffff-ffff-ffff-ffffffffffff",
            _expected_status=404,
        )


class TestOneClickUnsubscribe:
    """Tests for the one-click unsubscribe header feature."""

    @pytest.mark.parametrize("placeholder", ["unsubscribe_url", "unsub_link"])
    def test_one_click_unsub_checkbox_shown_when_placeholder_in_content(
        self,
        placeholder,
        client_request,
        mock_get_template_categories,
        mock_get_limit_stats,
        mocker,
        fake_uuid,
        app_,
    ):
        app_.config["ONE_CLICK_UNSUB_ALL_SERVICES"] = True
        current_user.verified_phonenumber = True

        mocker.patch(
            "app.service_api_client.get_service_template",
            return_value={
                "data": template_json(
                    SERVICE_ONE_ID,
                    fake_uuid,
                    type_="email",
                    content=f"Hello (({placeholder}))",
                    subject="Subject",
                )
            },
        )

        page = client_request.get(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        )

        assert page.select_one("#custom-unsub-url-setting") is not None

    def test_one_click_unsub_checkbox_not_shown_without_placeholder_in_content(
        self,
        client_request,
        mock_get_template_categories,
        mock_get_limit_stats,
        mocker,
        fake_uuid,
        app_,
    ):
        app_.config["ONE_CLICK_UNSUB_ALL_SERVICES"] = True
        current_user.verified_phonenumber = True

        mocker.patch(
            "app.service_api_client.get_service_template",
            return_value={
                "data": template_json(
                    SERVICE_ONE_ID,
                    fake_uuid,
                    type_="email",
                    content="No placeholder here",
                    subject="Subject",
                )
            },
        )

        page = client_request.get(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        )

        setting = page.select_one("#custom-unsub-url-setting")
        assert setting is not None
        assert "hidden" in setting.get("class", [])

    def test_one_click_unsub_checkbox_not_shown_when_feature_disabled(
        self,
        client_request,
        mock_get_template_categories,
        mock_get_limit_stats,
        mocker,
        fake_uuid,
        app_,
    ):
        app_.config["ONE_CLICK_UNSUB_ALL_SERVICES"] = False
        app_.config["ONE_CLICK_UNSUB_SERVICE_IDS"] = []
        current_user.verified_phonenumber = True

        mocker.patch(
            "app.service_api_client.get_service_template",
            return_value={
                "data": template_json(
                    SERVICE_ONE_ID,
                    fake_uuid,
                    type_="email",
                    content="Hello ((unsubscribe_url))",
                    subject="Subject",
                )
            },
        )

        page = client_request.get(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        )

        assert page.select_one("#custom-unsub-url-setting") is None

    def test_one_click_unsub_checkbox_shown_when_service_in_allowlist(
        self,
        client_request,
        mock_get_template_categories,
        mock_get_limit_stats,
        mocker,
        fake_uuid,
        app_,
    ):
        app_.config["ONE_CLICK_UNSUB_ALL_SERVICES"] = False
        app_.config["ONE_CLICK_UNSUB_SERVICE_IDS"] = [SERVICE_ONE_ID]
        current_user.verified_phonenumber = True

        mocker.patch(
            "app.service_api_client.get_service_template",
            return_value={
                "data": template_json(
                    SERVICE_ONE_ID,
                    fake_uuid,
                    type_="email",
                    content="Hello ((unsubscribe_url))",
                    subject="Subject",
                )
            },
        )

        page = client_request.get(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        )

        assert page.select_one("#custom-unsub-url-setting") is not None

    def test_create_email_template_sends_use_custom_unsubscribe_url(
        self,
        client_request,
        mock_create_service_template,
        mock_get_template_categories,
        mock_get_template_folders,
        mock_get_service_template_when_no_template_exists,
        mock_get_limit_stats,
        app_,
        fake_uuid,
    ):
        app_.config["ONE_CLICK_UNSUB_ALL_SERVICES"] = True

        client_request.post(
            ".add_service_template",
            service_id=SERVICE_ONE_ID,
            template_type="email",
            _data={
                "name": "My email template",
                "subject": "Hello",
                "template_content": "Body with ((unsubscribe_url))",
                "template_type": "email",
                "template_category_id": TESTING_TEMPLATE_CATEGORY,
                "service": SERVICE_ONE_ID,
                "process_type": None,
                "button_pressed": "save",
                "use_custom_unsubscribe_url": "y",
            },
            _follow_redirects=True,
        )

        mock_create_service_template.assert_called_once()
        assert mock_create_service_template.call_args.args == (
            "My email template",
            "email",
            "Body with ((unsubscribe_url))",
            SERVICE_ONE_ID,
            "Hello",
            None,
            None,
            TESTING_TEMPLATE_CATEGORY,
        )
        assert mock_create_service_template.call_args.kwargs["use_custom_unsubscribe_url"] is True

    def test_edit_email_template_with_use_custom_unsubscribe_url_checked(
        self,
        client_request,
        mock_update_service_template,
        mock_get_template_categories,
        mock_get_limit_stats,
        mocker,
        fake_uuid,
        app_,
    ):
        app_.config["ONE_CLICK_UNSUB_ALL_SERVICES"] = True
        current_user.verified_phonenumber = True

        mocker.patch(
            "app.service_api_client.get_service_template",
            return_value={
                "data": template_json(
                    SERVICE_ONE_ID,
                    fake_uuid,
                    name="My email template",
                    type_="email",
                    content="Body with ((unsubscribe_url))",
                    subject="Hello",
                )
            },
        )

        client_request.post(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
            _data={
                "id": fake_uuid,
                "name": "My email template",
                "subject": "Hello",
                "template_content": "Body with ((unsubscribe_url))",
                "template_type": "email",
                "template_category_id": DEFAULT_TEMPLATE_CATEGORY_LOW,
                "service": SERVICE_ONE_ID,
                "process_type": DEFAULT_PROCESS_TYPE,
                "button_pressed": "save",
                "use_custom_unsubscribe_url": "y",  # checkbox checked
            },
            _expected_status=302,
        )

        mock_update_service_template.assert_called_with(
            fake_uuid,
            "My email template",
            "email",
            "Body with ((unsubscribe_url))",
            SERVICE_ONE_ID,
            "Hello",
            DEFAULT_PROCESS_TYPE,
            DEFAULT_TEMPLATE_CATEGORY_LOW,
            False,
            use_custom_unsubscribe_url=True,
        )

    def test_use_custom_unsubscribe_url_preserved_when_loading_edit_form(
        self,
        client_request,
        mock_get_template_categories,
        mock_get_limit_stats,
        mocker,
        fake_uuid,
        app_,
    ):
        app_.config["ONE_CLICK_UNSUB_ALL_SERVICES"] = True
        current_user.verified_phonenumber = True

        mocker.patch(
            "app.service_api_client.get_service_template",
            return_value={
                "data": {
                    **template_json(
                        SERVICE_ONE_ID,
                        fake_uuid,
                        name="My email template",
                        type_="email",
                        content="Body with ((unsubscribe_url))",
                        subject="Hello",
                    ),
                    "use_custom_unsubscribe_url": True,
                }
            },
        )

        page = client_request.get(
            ".edit_service_template",
            service_id=SERVICE_ONE_ID,
            template_id=fake_uuid,
        )

        checkbox = page.select_one("input[name=use_custom_unsubscribe_url]")
        assert checkbox is not None
        assert checkbox.has_attr("checked")
