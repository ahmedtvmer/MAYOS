#!/usr/bin/env python3
"""Check a Flutter web build before and after it goes to Cloudflare Pages (#439).

    check_web_build.py local BUILD_DIR
        Fail when a file the app needs to start is missing or empty in BUILD_DIR.

    check_web_build.py live DEPLOYMENT_URL BUILD_DIR
        Fetch the same files from DEPLOYMENT_URL/app/ and fail when any is not a
        200 with the right content type, when a missing asset is not a real 404,
        when an app route does not serve the app page, or when the security
        headers from mobile/web/_headers are missing.

    check_web_build.py build-info DEPLOYMENT_URL [--expect-commit COMMIT]
        Read DEPLOYMENT_URL/app/build.json and print it as JSON. With
        --expect-commit, exit 1 when the deployed commit does not match.

Commands exit 1 and name every problem on stderr.
"""

import json
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


REQUIRED_FILES = (
    "index.html",
    "404.html",
    "flutter.js",
    "flutter_bootstrap.js",
    "main.dart.js",
    "version.json",
    "build.json",
    "service-worker.js",
    "assets/AssetManifest.bin.json",
    "assets/FontManifest.json",
    "assets/fonts/MaterialIcons-Regular.otf",
    "canvaskit/canvaskit.js",
    "canvaskit/canvaskit.wasm",
)

#: A path that never exists; the live check needs it to answer a real 404.
PROBE_PATH = "assets/__deploy_probe__.json"
#: An app route rewritten to the app page by the generated _redirects.
APP_ROUTE = "login"
SECURITY_HEADERS = ("content-security-policy", "strict-transport-security", "x-content-type-options")

CONTENT_TYPES = {
    ".html": "text/html",
    ".js": "javascript",
    ".json": "json",
    ".wasm": "application/wasm",
    ".otf": "font",
    ".ttf": "font",
    ".woff": "font",
    ".woff2": "font",
}


def font_files(build: Path) -> list[str]:
    """Every font asset listed in FontManifest.json, relative to BUILD_DIR."""
    manifest = build / "assets" / "FontManifest.json"
    families = json.loads(manifest.read_text(encoding="utf-8"))
    return sorted({
        "assets/" + font["asset"]
        for family in families
        for font in family.get("fonts", [])
    })


def emoji_files(build: Path) -> list[str]:
    """The emoji fonts this Flutter version asks for; web/fallback-fonts must hold each one."""
    script = build / "main.dart.js"
    if not script.is_file():
        return []
    names = re.findall(r"notocoloremoji/[\w./-]+\.woff2", script.read_text(encoding="utf-8", errors="replace"))
    return sorted({"fallback-fonts/" + name for name in names})


def required_files(build: Path) -> list[str]:
    files = [*REQUIRED_FILES, *emoji_files(build)]
    manifest = build / "assets" / "FontManifest.json"
    if manifest.is_file() and manifest.stat().st_size:
        try:
            files += [path for path in font_files(build) if path not in files]
        except (ValueError, KeyError, TypeError) as error:
            raise BuildProblem([f"assets/FontManifest.json is not a valid font manifest: {error}"])
    return files


class BuildProblem(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def check_local(build: Path) -> list[str]:
    if not build.is_dir():
        return [f"{build} does not exist"]
    try:
        files = required_files(build)
    except BuildProblem as error:
        return error.problems
    problems = []
    for relative in files:
        path = build / relative
        if not path.is_file():
            problems.append(f"{relative} is missing")
        elif path.stat().st_size == 0:
            problems.append(f"{relative} is empty")
    return problems


@dataclass
class Response:
    status: int
    content_type: str
    headers: dict[str, str]
    body: bytes = b""


def fetch(url: str) -> Response:
    request = urllib.request.Request(url, headers={"User-Agent": "mayos-deploy-check"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            status, headers = response.status, response.headers
    except urllib.error.HTTPError as error:
        body = error.read()
        status, headers = error.code, error.headers
    lowered = {key.lower(): value for key, value in headers.items()}
    return Response(status, lowered.get("content-type", ""), lowered, body)


def expected_type(relative: str) -> str | None:
    return CONTENT_TYPES.get(Path(relative).suffix.lower())


def _missing_headers(response: Response) -> list[str]:
    return [name for name in SECURITY_HEADERS if name not in response.headers]


def check_live(base_url: str, build: Path, fetcher=fetch) -> list[str]:
    app = base_url.rstrip("/") + "/app/"
    problems = []
    try:
        files = required_files(build)
    except BuildProblem as error:
        return error.problems
    for relative in [name for name in files if name != "404.html"]:
        response = fetcher(app + relative)
        if response.status != 200:
            problems.append(f"{relative}: HTTP {response.status}, expected 200")
            continue
        wanted = expected_type(relative)
        if not relative.endswith(".html") and response.content_type.startswith("text/html"):
            problems.append(f"{relative}: served as text/html")
            continue
        if wanted and wanted not in response.content_type:
            problems.append(f"{relative}: content type {response.content_type!r}, expected {wanted}")
        if relative in ("index.html", "main.dart.js") and (missing := _missing_headers(response)):
            problems.append(f"{relative}: missing headers {', '.join(missing)}")
        if relative == "build.json":
            cache_control = response.headers.get("cache-control", "")
            if re.search(r"\bmax-age=([1-9]\d*)", cache_control, re.IGNORECASE):
                problems.append(
                    f"{relative}: cache-control {cache_control!r} sets long caching"
                )

    probe = fetcher(app + PROBE_PATH)
    if probe.status != 404:
        problems.append(f"{PROBE_PATH}: HTTP {probe.status}, expected 404 for a missing asset")
    elif missing := _missing_headers(probe):
        problems.append(f"404 response: missing headers {', '.join(missing)}")

    route = fetcher(app + APP_ROUTE)
    if route.status != 200 or not route.content_type.startswith("text/html"):
        problems.append(f"app route /app/{APP_ROUTE}: HTTP {route.status} {route.content_type!r}, expected the app page")
    return problems


def check_live_with_retries(base_url: str, build: Path, attempts: int = 4, wait_seconds: float = 10) -> list[str]:
    """A fresh Pages deployment can take a few seconds to serve every file."""
    problems: list[str] = []
    for attempt in range(attempts):
        problems = check_live(base_url, build)
        if not problems:
            return []
        if attempt + 1 < attempts:
            time.sleep(wait_seconds)
    return problems


def read_build_info(base_url: str, fetcher=fetch) -> dict[str, Any]:
    """Fetch and validate /app/build.json from a live Pages deployment."""
    url = base_url.rstrip("/") + "/app/build.json"
    response = fetcher(url)
    if response.status != 200:
        raise BuildProblem([f"build.json: HTTP {response.status}, expected 200"])
    if "json" not in response.content_type:
        raise BuildProblem([
            f"build.json: content type {response.content_type!r}, expected json"
        ])
    try:
        data = json.loads(response.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise BuildProblem([f"build.json: invalid JSON: {error}"])
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("commit"), str)
        or not data["commit"].strip()
    ):
        raise BuildProblem(["build.json: missing string 'commit' field"])
    return data


def main(argv: list[str], fetcher=fetch) -> int:
    if len(argv) == 3 and argv[1] == "local":
        where = argv[2]
        problems = check_local(Path(where))
    elif len(argv) == 4 and argv[1] == "live":
        where = argv[2]
        problems = check_live_with_retries(where, Path(argv[3]))
    elif len(argv) in (3, 5) and argv[1] == "build-info":
        where = argv[2]
        expected_commit = None
        if len(argv) == 5:
            if argv[3] != "--expect-commit" or not argv[4].strip():
                print(__doc__, file=sys.stderr)
                return 2
            expected_commit = argv[4].strip()
        try:
            info = read_build_info(where, fetcher=fetcher)
        except BuildProblem as error:
            print(f"error: web build check failed for {where}:", file=sys.stderr)
            for problem in error.problems:
                print(f"  - {problem}", file=sys.stderr)
            return 1
        if expected_commit is not None and info["commit"] != expected_commit:
            print(
                f"error: {where} runs commit {info['commit']!r}, expected {expected_commit!r}",
                file=sys.stderr,
            )
            return 1
        print(json.dumps(info))
        return 0
    else:
        print(__doc__, file=sys.stderr)
        return 2
    if problems:
        print(f"error: web build check failed for {where}:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print(f"web build check passed for {where}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
