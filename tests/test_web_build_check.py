"""Web deploy hardening (#439): build check, live check, 404 page and startup error."""

import json
import re
from pathlib import Path

import pytest

from scripts.assemble_web import assemble
from scripts.check_web_build import (
    PROBE_PATH,
    REQUIRED_FILES,
    Response,
    check_live,
    check_local,
    main,
)


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "mobile" / "web"
DEPLOY_SCRIPT = ROOT / "scripts" / "deploy_web.sh"
FONT = "fonts/BaiJamjuree-Bold.ttf"


def _build(tmp_path: Path) -> Path:
    build = tmp_path / "web"
    for relative in REQUIRED_FILES:
        path = build / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
    (build / "assets" / "FontManifest.json").write_text(
        json.dumps([
            {"family": "MaterialIcons", "fonts": [{"asset": "fonts/MaterialIcons-Regular.otf"}]},
            {"family": "BaiJamjuree", "fonts": [{"asset": FONT, "weight": 700}]},
        ]),
        encoding="utf-8",
    )
    (build / "assets" / FONT).parent.mkdir(parents=True, exist_ok=True)
    (build / "assets" / FONT).write_bytes(b"font")
    return build


def test_a_complete_build_passes(tmp_path):
    assert check_local(_build(tmp_path)) == []


@pytest.mark.parametrize("relative", ["main.dart.js", "flutter_bootstrap.js", "404.html", "canvaskit/canvaskit.wasm"])
def test_a_missing_startup_file_is_named(tmp_path, relative):
    build = _build(tmp_path)
    (build / relative).unlink()

    assert check_local(build) == [f"{relative} is missing"]


def test_an_empty_startup_file_is_named(tmp_path):
    build = _build(tmp_path)
    (build / "assets" / "AssetManifest.bin.json").write_text("", encoding="utf-8")

    assert check_local(build) == ["assets/AssetManifest.bin.json is empty"]


def test_every_font_in_the_font_manifest_must_exist(tmp_path):
    build = _build(tmp_path)
    (build / "assets" / FONT).unlink()

    assert check_local(build) == [f"assets/{FONT} is missing"]


def test_every_emoji_font_the_app_asks_for_must_be_in_the_build(tmp_path):
    build = _build(tmp_path)
    name = "notocoloremoji/v32/abc-D_e.9.woff2"
    (build / "main.dart.js").write_text(f'x("Noto Color Emoji 9","{name}")', encoding="utf-8")

    assert check_local(build) == [f"fallback-fonts/{name} is missing"]

    font = build / "fallback-fonts" / name
    font.parent.mkdir(parents=True)
    font.write_bytes(b"font")
    assert check_local(build) == []


def test_emoji_come_from_this_site_and_not_from_google():
    bootstrap = (WEB / "flutter_bootstrap.js").read_text(encoding="utf-8")
    headers = (WEB / "_headers").read_text(encoding="utf-8")

    assert "fontFallbackBaseUrl: new URL('fallback-fonts/', document.baseURI).href" in bootstrap
    assert "https://fonts.gstatic.com" not in headers
    fonts = sorted((WEB / "fallback-fonts" / "notocoloremoji" / "v32").glob("*.woff2"))
    assert len(fonts) == 12
    assert all(font.read_bytes()[:4] == b"wOF2" for font in fonts)
    assert (WEB / "fallback-fonts" / "notocoloremoji" / "OFL.txt").is_file()


def test_a_font_manifest_that_is_not_json_is_refused(tmp_path):
    build = _build(tmp_path)
    (build / "assets" / "FontManifest.json").write_text("<!doctype html>", encoding="utf-8")

    problems = check_local(build)

    assert len(problems) == 1
    assert problems[0].startswith("assets/FontManifest.json is not a valid font manifest")


def test_the_command_exits_non_zero_and_names_the_file(tmp_path, capsys):
    build = _build(tmp_path)
    (build / "main.dart.js").unlink()

    assert main(["check_web_build.py", "local", str(build)]) == 1
    assert "main.dart.js is missing" in capsys.readouterr().err


SECURE = {
    "content-security-policy": "default-src 'self'",
    "strict-transport-security": "max-age=31536000",
    "x-content-type-options": "nosniff",
}
TYPES = {".html": "text/html; charset=utf-8", ".js": "application/javascript", ".json": "application/json",
         ".wasm": "application/wasm", ".otf": "font/otf", ".ttf": "font/ttf"}


def _site(overrides=None):
    """A fake deployment: real files answer 200 with their type, anything else 404."""
    overrides = overrides or {}

    def fetch(url: str) -> Response:
        relative = url.split("/app/", 1)[1]
        if relative in overrides:
            return overrides[relative]
        if relative == "login":
            return Response(200, "text/html; charset=utf-8", dict(SECURE))
        if relative == PROBE_PATH:
            return Response(404, "text/html; charset=utf-8", dict(SECURE))
        return Response(200, TYPES[Path(relative).suffix], dict(SECURE))

    return fetch


def test_a_healthy_deployment_passes(tmp_path):
    assert check_live("https://abc123.mayos.pages.dev", _build(tmp_path), _site()) == []


def test_a_file_served_as_the_app_page_fails(tmp_path):
    fetch = _site({"assets/FontManifest.json": Response(200, "text/html; charset=utf-8", dict(SECURE))})

    assert check_live("https://x.mayos.pages.dev", _build(tmp_path), fetch) == [
        "assets/FontManifest.json: served as text/html"
    ]


def test_a_missing_file_on_the_deployment_fails(tmp_path):
    fetch = _site({"main.dart.js": Response(404, "text/html", dict(SECURE))})

    assert check_live("https://x.mayos.pages.dev", _build(tmp_path), fetch) == [
        "main.dart.js: HTTP 404, expected 200"
    ]


def test_a_missing_asset_that_is_not_a_real_404_fails(tmp_path):
    fetch = _site({PROBE_PATH: Response(200, "text/html; charset=utf-8", dict(SECURE))})

    assert check_live("https://x.mayos.pages.dev", _build(tmp_path), fetch) == [
        f"{PROBE_PATH}: HTTP 200, expected 404 for a missing asset"
    ]


def test_missing_security_headers_fail_on_the_page_and_the_404(tmp_path):
    bare = {"content-security-policy": "default-src 'self'"}
    fetch = _site({
        "index.html": Response(200, "text/html", bare),
        PROBE_PATH: Response(404, "text/html", bare),
    })

    assert check_live("https://x.mayos.pages.dev", _build(tmp_path), fetch) == [
        "index.html: missing headers strict-transport-security, x-content-type-options",
        "404 response: missing headers strict-transport-security, x-content-type-options",
    ]


def test_an_app_route_must_serve_the_app_page(tmp_path):
    fetch = _site({"login": Response(404, "text/html", dict(SECURE))})

    assert check_live("https://x.mayos.pages.dev", _build(tmp_path), fetch) == [
        "app route /app/login: HTTP 404 'text/html', expected the app page"
    ]


def test_the_app_404_page_is_assembled_under_app_only(tmp_path):
    flutter = tmp_path / "flutter"
    flutter.mkdir()
    (flutter / "index.html").write_text('<base href="/app/">', encoding="utf-8")
    (flutter / "404.html").write_text("not found", encoding="utf-8")
    landing = tmp_path / "landing"
    landing.mkdir()
    (landing / "index.html").write_text("landing", encoding="utf-8")
    output = tmp_path / "output"

    assemble(flutter, landing, output)

    assert (output / "app" / "404.html").read_text(encoding="utf-8") == "not found"
    # The root keeps Pages' landing fallback (ADR 086).
    assert not (output / "404.html").exists()


def test_the_404_page_has_no_script_and_links_back_to_the_app():
    page = (WEB / "404.html").read_text(encoding="utf-8")

    assert "<script" not in page
    assert 'href="/app/"' in page
    assert 'src="/app/mayos-lockup-white.png"' in page


def test_the_deploy_script_cleans_checks_before_upload_and_checks_a_preflight_first():
    script = DEPLOY_SCRIPT.read_text(encoding="utf-8")

    clean = script.index("rm -rf build/web build/pages")
    build = script.index("flutter build web")
    local_check = script.index("check_web_build.py local build/web")
    assembly = script.index("assemble_web.py")
    preflight = script.index("deploy_and_check preflight")
    production = script.index('deploy_and_check "$branch"')
    assert clean < build < local_check < assembly < preflight < production
    assert "check_web_build.py live" in script
    assert "Rollback" in script


def test_the_startup_error_panel_has_a_reload_button_and_no_inline_script():
    page = (WEB / "index.html").read_text(encoding="utf-8")

    assert re.search(r'<div id="mayos-startup-error" role="alert" hidden>', page)
    assert 'id="mayos-startup-reload"' in page
    assert "onclick" not in page
    for tag in re.findall(r"<script\b[^>]*>", page):
        assert "src=" in tag


def test_the_bootstrap_catches_failures_and_watches_for_the_first_frame():
    bootstrap = (WEB / "flutter_bootstrap.js").read_text(encoding="utf-8")

    assert "onEntrypointLoaded" in bootstrap
    assert "FIRST_FRAME_TIMEOUT_MS = 20000" in bootstrap
    assert "STARTUP_TIMEOUT_MS = 90000" in bootstrap
    assert ".catch((error) => mayosStartup.fail('loader_failed', error))" in bootstrap
    assert "mayosStartup.fail('engine_failed', error)" in bootstrap
    # A failed same-origin script (main.dart.js) fails at once; other origins are ignored.
    assert "fail('script_failed'" in bootstrap
    assert ".origin !== window.location.origin) return;" in bootstrap
    # The watchdog for the first frame starts only once the engine is ready.
    assert bootstrap.index("initializeEngine(") < bootstrap.index(
        "mayosStartup.watch(mayosStartup.FIRST_FRAME_TIMEOUT_MS"
    )
