"""Every API path the app calls has a connection-failure route template (#691).

A path missing from the allowlist is still private (it is reported as
/unknown), but the owner then cannot see which route failed.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "mobile" / "lib"
TEMPLATES = LIB / "src" / "core" / "connection_route_templates.dart"

# A Dio call whose first argument is a path literal: _dio.get<dynamic>('/a/$id').
# The literal ends at the quote before the argument's comma or bracket, so an
# interpolation with its own quotes (${accept ? 'accept' : 'dismiss'}) stays inside.
CALL = re.compile(r"\.(?:get|post|put|patch|delete)(?:<[^>]*>)?\(\s*'(/[a-z].*?)'\s*[,)]", re.S)
INTERPOLATION = re.compile(r"\$\{[^}]*\}|\$[A-Za-z_]\w*")


def _templates() -> list[re.Pattern[str]]:
    routes = re.findall(r"^  '(/[^']*)',$", TEMPLATES.read_text(encoding="utf-8"), re.M)
    return [re.compile("^" + "[^/]+".join(map(re.escape, route.split("{id}"))) + "$") for route in routes]


def _called_paths() -> set[str]:
    paths = set()
    for source in LIB.rglob("*.dart"):
        if source == TEMPLATES:
            continue
        for literal in CALL.findall(source.read_text(encoding="utf-8")):
            paths.add(INTERPOLATION.sub("x", literal).split("?")[0])
    return paths


def test_every_called_api_path_has_a_route_template():
    templates = _templates()
    paths = _called_paths()

    assert len(paths) > 100  # the scan still finds the app's calls
    missing = sorted(path for path in paths if not any(t.match(path) for t in templates))
    assert missing == []
