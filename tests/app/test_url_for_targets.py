import re
from pathlib import Path

APP_DIR = Path(__file__).parents[2] / "app"

# Matches url_for("main.x") and url_for(".x"), but not gca_url_for() or targets built at runtime
URL_FOR_TARGET = re.compile(r"""\burl_for\(\s*(?P<quote>['"])(?P<target>(?:main)?\.\w+)(?P=quote)\s*[,)]""")


def _url_for_targets():
    for path in sorted(APP_DIR.rglob("*")):
        if path.suffix not in {".py", ".html"}:
            continue

        source = path.read_text(encoding="utf-8")
        for match in URL_FOR_TARGET.finditer(source):
            line = source.count("\n", 0, match.start()) + 1
            yield f"{path.relative_to(APP_DIR.parent)}:{line}", match["target"]


def test_url_for_targets_exist(app_):
    targets = list(_url_for_targets())
    assert targets, "No url_for() calls found, so nothing was checked"

    missing = [
        f"{location} {target}"
        for location, target in targets
        # a leading dot means "in the current blueprint", which is always main
        if (f"main{target}" if target.startswith(".") else target) not in app_.view_functions
    ]

    assert not missing, "url_for() points to endpoints which do not exist:\n" + "\n".join(missing)
