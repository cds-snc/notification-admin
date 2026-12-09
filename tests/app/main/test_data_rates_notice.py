import pytest
from app.main.data_rates_notice import contains_link


@pytest.mark.parametrize(
    "content",
    [
        "Go to https://canada.ca",
        "Go to http://canada.ca/en",
        "Go to example.com",
        "Go to www.example.com",
        "Visit WWW.EXAMPLE.COM.",
        "See canada.ca/en/services for details",
        "Apply at (forms.gc.ca)",
        "Visit travel.gc.ca or quebec.qc.ca",
        "Check status.example.org, then reply",
        "Book at my-clinic.health.ca:8443/book",
        "Download the app at notify.dev",
    ],
)
def test_contains_link(content):
    assert contains_link(content)


@pytest.mark.parametrize(
    "content",
    [
        "",
        None,
        "Hello ((name))",
        "Email us at help@example.com",
        "Hello.World",
        "Meet Mr.Smith at 3 p.m., e.g. near St.John",
        "Version 1.5 costs $2.99",
        "Open report.pdf",
        "Your code is ABC.DEF123",
        "Please.do reply",
    ],
)
def test_does_not_contain_link(content):
    assert not contains_link(content)
