"""
Link integrity test: every url_for() must point to an endpoint which exists.

What it does
    Reads the source of every .py and .html file under app/, picks out each call such as
    url_for("main.x") or url_for(".x"), and checks that the endpoint is registered on the app.

Why we need it
    url_for() is only resolved when its line runs. Removing or renaming a view leaves the calls
    to it in place, and each one raises a BuildError (an error page for the user) the next time
    it is reached. Other tests only notice if they load that page and go down that branch.
    This test reads the source instead, so it also covers lines no other test runs. It was
    added ahead of the removal of the letters feature, which deletes many views.

    The Cypress dead link check does not replace it: that one follows the links of selected
    public pages on staging, after the code has been merged and deployed.

What it does not catch
    - targets built at runtime, e.g. url_for(back_link) or url_for(item["link"])
    - endpoint names used outside of url_for(), e.g. the lists in app/navigation.py
    - hardcoded paths, e.g. href="/services" or URLs written in JavaScript
    - links to other blueprints, e.g. url_for("static", ...)
    - missing or wrong URL parameters for an endpoint which does exist
    Search for these by hand when removing a view.

When it fails
    Update or remove the url_for() call listed in the failure message, or restore the view.
    Commented out calls are checked too, so delete those rather than leaving them behind.
"""

import re
from pathlib import Path

APP_DIR = Path(__file__).parents[2] / "app"

# Matches url_for("main.x") and url_for(".x"), but not gca_url_for() or targets built at runtime
URL_FOR_TARGET = re.compile(r"""\burl_for\(\s*(?P<quote>['"])(?P<target>(?:main)?\.[^'"\n]+)(?P=quote)\s*[,)]""")

# Links which were already broken when this test was added. Do not add to this list to silence a
# failure. Remove an entry once its link is fixed; the test fails until you do.
KNOWN_BROKEN = {
    # the leading dot makes this "main.main.index"; "main.index" was most likely intended
    ("app/main/views/dashboard.py", ".main.index"),
    # there is no view for this endpoint
    ("app/templates/views/verify-mobile.html", ".text-not-received-2"),
}


def _url_for_targets():
    for path in sorted(APP_DIR.rglob("*")):
        if path.suffix not in {".py", ".html"}:
            continue

        source = path.read_text(encoding="utf-8")
        for match in URL_FOR_TARGET.finditer(source):
            line = source.count("\n", 0, match.start()) + 1
            yield path.relative_to(APP_DIR.parent).as_posix(), line, match["target"]


def test_url_for_targets_exist(app_):
    targets = list(_url_for_targets())
    assert targets, "No url_for() calls found, so nothing was checked"

    broken = [
        (path, line, target)
        for path, line, target in targets
        # a leading dot means "in the current blueprint", which is always main
        if (f"main{target}" if target.startswith(".") else target) not in app_.view_functions
    ]

    missing = [f"{path}:{line} {target}" for path, line, target in broken if (path, target) not in KNOWN_BROKEN]
    assert not missing, "url_for() points to endpoints which do not exist:\n" + "\n".join(missing)

    fixed = KNOWN_BROKEN - {(path, target) for path, _, target in broken}
    assert not fixed, f"No longer broken, remove from KNOWN_BROKEN: {fixed}"
