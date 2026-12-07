from app.utils import get_logo_cdn_domain
from bs4 import BeautifulSoup
from flask import url_for
from notifications_python_client.errors import HTTPError
from notifications_utils.email_assets import email_asset_urls

from tests import template_version_json
from tests.conftest import create_email_branding, set_config


def test_view_template_version(
    logged_in_client,
    api_user_active,
    mock_login,
    mock_get_service,
    mock_get_template_version,
    mock_get_user,
    mock_get_user_by_email,
    mock_has_permissions,
    fake_uuid,
):
    service_id = fake_uuid
    template_id = fake_uuid
    version = 1
    all_versions_link = url_for("main.view_template_versions", service_id=service_id, template_id=template_id)
    resp = logged_in_client.get(
        url_for(
            ".view_template_version",
            service_id=service_id,
            template_id=template_id,
            version=version,
        )
    )

    assert resp.status_code == 200
    resp_data = resp.get_data(as_text=True)
    template = mock_get_template_version(service_id, template_id, version)
    assert api_user_active["name"] in resp_data
    assert template["data"]["content"] in resp_data
    assert all_versions_link in resp_data
    mock_get_template_version.assert_called_with(service_id, template_id, version)


def test_view_template_versions(
    logged_in_client,
    api_user_active,
    mock_login,
    mock_get_service,
    mock_get_template_versions,
    mock_get_service_template,
    mock_get_user,
    mock_get_user_by_email,
    mock_has_permissions,
    fake_uuid,
):
    service_id = fake_uuid
    template_id = fake_uuid
    resp = logged_in_client.get(url_for(".view_template_versions", service_id=service_id, template_id=template_id))

    assert resp.status_code == 200
    resp_data = resp.get_data(as_text=True)
    versions = mock_get_template_versions(service_id, template_id)
    assert api_user_active["name"] in resp_data
    assert versions["data"][0]["content"] in resp_data
    mock_get_template_versions.assert_called_with(service_id, template_id)


def test_view_template_versions_render_branding_for_each_version(
    app_,
    mocker,
    logged_in_client,
    api_user_active,
    mock_login,
    mock_get_service,
    mock_get_service_template,
    mock_get_user,
    mock_get_user_by_email,
    mock_has_permissions,
    fake_uuid,
):
    service_id = fake_uuid
    template_id = fake_uuid
    versions = [
        template_version_json(
            service_id,
            template_id,
            api_user_active,
            name="French header without footer",
            type_="email",
            version=3,
        ),
        template_version_json(
            service_id,
            template_id,
            api_user_active,
            name="No header with footer",
            type_="email",
            version=2,
        ),
        template_version_json(
            service_id,
            template_id,
            api_user_active,
            name="Custom header with footer",
            type_="email",
            version=1,
        ),
    ]
    versions[0].update(header_type="gc_fr", header_email_branding_id=None, footer_type="none")
    versions[1].update(header_type="none", header_email_branding_id=None, footer_type="wordmark")
    versions[2].update(header_type="custom", header_email_branding_id="history-logo", footer_type="wordmark")
    mocker.patch("app.service_api_client.get_service_template_versions", return_value={"data": versions})
    mocker.patch(
        "app.email_branding.email_branding_client.get_email_branding",
        return_value=create_email_branding("history-logo"),
    )

    with set_config(app_, "FF_TEMPLATE_EMAIL_BRANDING", True):  # TODO: REMOVE WHEN FF_TEMPLATE_EMAIL_BRANDING IS REMOVED
        response = logged_in_client.get(url_for(".view_template_versions", service_id=service_id, template_id=template_id))

    assert response.status_code == 200
    previews = BeautifulSoup(response.get_data(as_text=True), "html.parser").select("ol.list-decimal > li .template-preview")
    assert len(previews) == 3

    assets = email_asset_urls(get_logo_cdn_domain())
    french_header_images = [image["src"] for image in previews[0].select("img")]
    assert assets["gc-logo-fr.png"] in french_header_images
    assert assets["canada-logo.png"] not in french_header_images

    no_header_images = [image["src"] for image in previews[1].select("img")]
    assert assets["canada-logo.png"] in no_header_images
    assert assets["gc-logo-en.png"] not in no_header_images
    assert assets["gc-logo-fr.png"] not in no_header_images

    custom_header_images = [image["src"] for image in previews[2].select("img")]
    assert f"https://{get_logo_cdn_domain()}/example.png" in custom_header_images
    assert assets["canada-logo.png"] in custom_header_images


def test_view_template_versions_404s_for_template_in_another_service(
    mocker,
    logged_in_client,
    api_user_active,
    mock_login,
    mock_get_service,
    mock_get_template_versions,
    mock_get_user,
    mock_get_user_by_email,
    mock_has_permissions,
    fake_uuid,
):
    response = mocker.Mock(status_code=404)
    mocker.patch(
        "app.service_api_client.get_service_template",
        side_effect=HTTPError(response=response, message="No result found"),
    )
    resp = logged_in_client.get(url_for(".view_template_versions", service_id=fake_uuid, template_id=fake_uuid))

    assert resp.status_code == 404
    assert not mock_get_template_versions.called
