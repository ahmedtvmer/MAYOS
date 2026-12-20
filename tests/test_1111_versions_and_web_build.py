"""Ticket #1111: server/web commit visibility, build-time headers, and release retention."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scripts.assemble_web import assemble
from scripts.check_web_build import (
    PROBE_PATH,
    REQUIRED_FILES,
    BuildProblem,
    Response,
    check_live,
    main as check_web_main,
    read_build_info,
)
from svc import app as svc_app
from svc.app import create_app
from svc.schemas import HealthOut


ROOT = Path(__file__).resolve().parents[1]
WEB_HEADERS = ROOT / "mobile" / "web" / "_headers"
DEPLOY_SCRIPT = ROOT / "scripts" / "deploy_web.sh"
ASSEMBLE_SCRIPT = ROOT / "scripts" / "assemble_web.py"
CHECK_SCRIPT = ROOT / "scripts" / "check_web_build.py"
ROUTER_DART = ROOT / "mobile" / "lib" / "src" / "router.dart"


# ---------------------------------------------------------------------------
# 1. Server commit on /readyz and /healthz
# ---------------------------------------------------------------------------


def test_health_out_schema_defaults_commit_to_unknown():
    assert HealthOut(status="ready").commit == "unknown"
    assert HealthOut(status="ready", commit="abc1234").commit == "abc1234"


def test_readyz_and_healthz_report_git_commit_when_set(monkeypatch):
    monkeypatch.setenv("GIT_COMMIT", "0123456789abcdef")
    client = TestClient(create_app())

    for path in ("/readyz", "/healthz"):
        body = client.get(path).json()
        assert body["commit"] == "0123456789abcdef"
        assert set(body.keys()) == {"status", "commit", "details"}


def test_readyz_and_healthz_report_unknown_when_git_commit_unset(monkeypatch):
    monkeypatch.delenv("GIT_COMMIT", raising=False)
    client = TestClient(create_app())

    for path in ("/readyz", "/healthz"):
        body = client.get(path).json()
        assert body["commit"] == "unknown"


def test_readyz_reports_commit_when_ready(monkeypatch):
    monkeypatch.setenv("GIT_COMMIT", "fedcba9876543210")
    monkeypatch.setattr(
        svc_app,
        "readiness_snapshot",
        lambda: ("ready", {"model": True, "catalog": True, "storage": True, "draining": False}),
    )
    client = TestClient(create_app())

    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json()["commit"] == "fedcba9876543210"


# ---------------------------------------------------------------------------
# 2. Build output headers for production and staging (assemble_web.py)
# ---------------------------------------------------------------------------


def _csp_directives(headers_text: str) -> dict[str, list[str]]:
    match = re.search(r"(?im)^\s*Content-Security-Policy:\s*(.+)$", headers_text)
    assert match is not None, "Content-Security-Policy header not found"
    directives: dict[str, list[str]] = {}
    for part in match.group(1).split(";"):
        tokens = part.strip().split()
        if tokens:
            directives[tokens[0].lower()] = tokens[1:]
    return directives


def _minimal_site_inputs(tmp_path: Path, headers_text: str | None = None) -> tuple[Path, Path, Path]:
    flutter = tmp_path / "flutter"
    flutter.mkdir()
    (flutter / "index.html").write_text('<!doctype html><base href="/app/">', encoding="utf-8")
    (flutter / "main.dart.js").write_text("js", encoding="utf-8")
    (flutter / "_headers").write_text(
        WEB_HEADERS.read_text(encoding="utf-8") if headers_text is None else headers_text,
        encoding="utf-8",
    )
    landing = tmp_path / "landing"
    landing.mkdir()
    (landing / "index.html").write_text("MAYOS @@API_BASE_URL@@", encoding="utf-8")
    return flutter, landing, tmp_path / "output"


def test_production_assembly_keeps_prod_headers_and_leaves_tracked_file_unchanged(tmp_path, monkeypatch):
    before = WEB_HEADERS.read_bytes()
    monkeypatch.delenv("PAGES_BRANCH", raising=False)
    monkeypatch.delenv("MAYOS_API_BASE_URL", raising=False)
    flutter, landing, output = _minimal_site_inputs(tmp_path)

    assemble(flutter, landing, output)

    output_headers = (output / "_headers").read_text(encoding="utf-8")
    csp = _csp_directives(output_headers)
    assert "https://api.mayos.online" in csp["connect-src"]
    assert "https://api.mayos.online" in csp["img-src"]
    assert "https://staging.mayos.online" not in output_headers
    assert "Cache-Control: no-cache" in output_headers
    assert WEB_HEADERS.read_bytes() == before


def test_staging_assembly_writes_staging_api_into_output_headers_only(tmp_path, monkeypatch):
    before = WEB_HEADERS.read_bytes()
    monkeypatch.setenv("PAGES_BRANCH", "staging")
    monkeypatch.setenv("MAYOS_API_BASE_URL", "https://staging.mayos.online")
    flutter, landing, output = _minimal_site_inputs(tmp_path)

    assemble(flutter, landing, output)

    output_headers = (output / "_headers").read_text(encoding="utf-8")
    csp = _csp_directives(output_headers)
    assert "https://staging.mayos.online" in csp["connect-src"]
    assert "https://staging.mayos.online" in csp["img-src"]
    assert "https://api.mayos.online" not in csp["connect-src"]
    assert "https://api.mayos.online" not in csp["img-src"]
    assert WEB_HEADERS.read_bytes() == before
    assert "https://staging.mayos.online" not in WEB_HEADERS.read_text(encoding="utf-8")


@pytest.mark.parametrize("branch", [None, "", "main"])
@pytest.mark.parametrize("foreign_api", ["https://staging.mayos.online", "https://evil.example"])
def test_production_assembly_refuses_foreign_api_address(tmp_path, monkeypatch, branch, foreign_api):
    if branch is None:
        monkeypatch.delenv("PAGES_BRANCH", raising=False)
    else:
        monkeypatch.setenv("PAGES_BRANCH", branch)
    monkeypatch.setenv("MAYOS_API_BASE_URL", foreign_api)
    flutter, landing, output = _minimal_site_inputs(tmp_path)

    with pytest.raises(ValueError, match="production build"):
        assemble(flutter, landing, output)

    assert not (output / "_headers").exists()


def test_assembly_refuses_headers_missing_api_address(tmp_path, monkeypatch):
    monkeypatch.delenv("PAGES_BRANCH", raising=False)
    monkeypatch.delenv("MAYOS_API_BASE_URL", raising=False)
    broken_headers = (
        "/*\n"
        "  Content-Security-Policy: default-src 'self'; img-src 'self'; connect-src 'self'\n"
    )
    flutter, landing, output = _minimal_site_inputs(tmp_path, headers_text=broken_headers)

    with pytest.raises(ValueError, match="missing from CSP"):
        assemble(flutter, landing, output)


# ---------------------------------------------------------------------------
# 3. Reading build.json from a live URL and caching checks (check_web_build.py)
# ---------------------------------------------------------------------------


SECURE = {
    "content-security-policy": "default-src 'self'",
    "strict-transport-security": "max-age=31536000",
    "x-content-type-options": "nosniff",
}
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript",
    ".json": "application/json",
    ".wasm": "application/wasm",
    ".otf": "font/otf",
    ".ttf": "font/ttf",
}


def _complete_build(tmp_path: Path) -> Path:
    build = tmp_path / "web"
    for relative in REQUIRED_FILES:
        path = build / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
    (build / "assets" / "FontManifest.json").write_text(
        json.dumps([
            {"family": "MaterialIcons", "fonts": [{"asset": "fonts/MaterialIcons-Regular.otf"}]}
        ]),
        encoding="utf-8",
    )
    return build


def _fake_site(overrides=None):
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


def test_read_build_info_reads_live_build_json():
    payload = {
        "commit": "1111aaaa2222bbbb",
        "dirty": False,
        "api_base_url": "https://api.mayos.online",
        "built_at": "2026-12-21T00:00:00Z",
    }
    seen_urls: list[str] = []

    def fake_fetch(url: str) -> Response:
        seen_urls.append(url)
        return Response(
            200,
            "application/json",
            {"cache-control": "no-cache"},
            json.dumps(payload).encode("utf-8"),
        )

    assert read_build_info("https://mayos.online/", fetcher=fake_fetch) == payload
    assert seen_urls == ["https://mayos.online/app/build.json"]


def test_read_build_info_fails_on_non_200_or_missing_commit():
    def not_found(_url: str) -> Response:
        return Response(404, "text/html", {}, b"missing")

    with pytest.raises(BuildProblem, match="HTTP 404"):
        read_build_info("https://mayos.online", fetcher=not_found)

    def missing_commit(_url: str) -> Response:
        return Response(200, "application/json", {}, b'{"dirty": false}')

    with pytest.raises(BuildProblem, match="commit"):
        read_build_info("https://mayos.online", fetcher=missing_commit)


def test_check_web_build_cli_build_info_compares_expected_commit(capsys):
    payload = {
        "commit": "aaaabbbbccccdddd",
        "dirty": False,
        "api_base_url": "https://staging.mayos.online",
        "built_at": "2026-12-21T00:00:00Z",
    }

    def fake_fetch(_url: str) -> Response:
        return Response(200, "application/json", {}, json.dumps(payload).encode("utf-8"))

    rc_ok = check_web_main(
        ["check_web_build.py", "build-info", "https://staging.pages.dev", "--expect-commit", "aaaabbbbccccdddd"],
        fetcher=fake_fetch,
    )
    assert rc_ok == 0
    assert json.loads(capsys.readouterr().out) == payload

    rc_bad = check_web_main(
        ["check_web_build.py", "build-info", "https://staging.pages.dev", "--expect-commit", "othercommit"],
        fetcher=fake_fetch,
    )
    assert rc_bad == 1
    err = capsys.readouterr().err
    assert "aaaabbbbccccdddd" in err
    assert "othercommit" in err


def test_check_live_allows_no_cache_and_rejects_long_caching_on_build_json(tmp_path):
    build = _complete_build(tmp_path)

    no_cache = _fake_site({
        "build.json": Response(200, "application/json", {**SECURE, "cache-control": "no-cache"})
    })
    assert check_live("https://abc123.mayos.pages.dev", build, no_cache) == []

    long_cache = _fake_site({
        "build.json": Response(200, "application/json", {**SECURE, "cache-control": "public, max-age=86400"})
    })
    problems = check_live("https://abc123.mayos.pages.dev", build, long_cache)
    assert len(problems) == 1
    assert "build.json" in problems[0]
    assert "max-age=86400" in problems[0]


# ---------------------------------------------------------------------------
# 4. deploy_web.sh with fakes (build.json, retention, --redeploy, strict prod)
# ---------------------------------------------------------------------------


def _executable(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\nset -euo pipefail\n" + body, encoding="utf-8", newline="\n")
    path.chmod(0o755)


def _fake_deploy_workspace(tmp_path: Path):
    """Build an isolated repo copy with fake flutter, npx, git, and live check."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "mobile" / "web").mkdir(parents=True)
    (repo / "mobile" / "lib" / "src").mkdir(parents=True)
    (repo / "web_landing").mkdir(parents=True)

    shutil.copy2(DEPLOY_SCRIPT, repo / "scripts" / "deploy_web.sh")
    shutil.copy2(ASSEMBLE_SCRIPT, repo / "scripts" / "assemble_web.py")
    shutil.copy2(WEB_HEADERS, repo / "mobile" / "web" / "_headers")
    shutil.copy2(ROUTER_DART, repo / "mobile" / "lib" / "src" / "router.dart")
    (repo / "mobile" / "web" / "offline.html").write_text("offline", encoding="utf-8")
    (repo / "mobile" / "web" / "offline.js").write_text("js", encoding="utf-8")
    (repo / "mobile" / "web" / "workbox-config.cjs").write_text("module.exports = {};\n", encoding="utf-8")
    (repo / "web_landing" / "index.html").write_text("MAYOS @@API_BASE_URL@@", encoding="utf-8")

    # Stub check_web_build.py: run the real local check, log live checks without network.
    (repo / "scripts" / "check_web_build.py").write_text(
        f"""#!/usr/bin/env python3
import importlib.util, os, sys
from pathlib import Path

log_path = Path(os.environ["CALL_LOG"])
with log_path.open("a", encoding="utf-8") as handle:
    handle.write("check_web_build " + " ".join(sys.argv[1:]) + "\\n")

if sys.argv[1] == "local":
    spec = importlib.util.spec_from_file_location("real_check", {str(CHECK_SCRIPT)!r})
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    raise SystemExit(module.main(sys.argv))
raise SystemExit(0)
""",
        encoding="utf-8",
        newline="\n",
    )

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    call_log = tmp_path / "calls.log"
    call_log.write_text("", encoding="utf-8")

    required_sans_build_json = [f for f in REQUIRED_FILES if f != "build.json"]
    _executable(
        bin_dir / "flutter",
        f"""printf 'flutter %s\\n' "$*" >> "$CALL_LOG"
{sys.executable} - <<'PY'
import json, shutil
from pathlib import Path

build = Path("build/web")
for rel in {required_sans_build_json!r}:
    path = build / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("stub", encoding="utf-8")
(build / "assets" / "FontManifest.json").write_text(
    json.dumps([{{"family": "MaterialIcons", "fonts": [{{"asset": "fonts/MaterialIcons-Regular.otf"}}]}}]),
    encoding="utf-8",
)
shutil.copy2("web/_headers", build / "_headers")
PY
""",
    )
    _executable(
        bin_dir / "npx",
        """printf 'npx %s\\n' "$*" >> "$CALL_LOG"
case "$*" in
  *workbox-cli*)
    cat > build/web/service-worker.js <<'SW'
precacheAndRoute([{url: "index.html"}, {url: "offline.html"}]);
SW
    ;;
  *'pages deploy'*)
    echo "https://deadbeef.${PAGES_PROJECT:-mayos}.pages.dev"
    ;;
  *whoami*)
    exit 0
    ;;
esac
""",
    )
    _executable(
        bin_dir / "git",
        """case "$*" in
  *'rev-parse HEAD'*)
    printf '%s\\n' "${FAKE_GIT_COMMIT:-1111111111111111111111111111111111111111}"
    ;;
  *'status --porcelain'*)
    if [[ "${FAKE_GIT_DIRTY:-0}" == "1" ]]; then
      printf ' M dirty.txt\\n'
    fi
    ;;
  *)
    echo "unexpected git call: $*" >&2
    exit 2
    ;;
esac
""",
    )

    env = os.environ.copy()
    env.update({
        "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
        "CALL_LOG": str(call_log),
        "CLOUDFLARE_API_TOKEN": "fake-token",
        "MAYOS_WEB_ENV": str(tmp_path / "missing.env"),
    })
    return repo, call_log, env


def _run_deploy(repo: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(repo / "scripts" / "deploy_web.sh"), *args],
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )


def test_deploy_web_writes_build_json_handles_staging_headers_and_keeps_newest_three(tmp_path):
    repo, _call_log, base_env = _fake_deploy_workspace(tmp_path)
    tracked_headers = repo / "mobile" / "web" / "_headers"
    tracked_before = tracked_headers.read_bytes()

    # 1. Staging deploy with dirty checkout
    env = {
        **base_env,
        "PAGES_BRANCH": "staging",
        "MAYOS_API_BASE_URL": "https://staging.mayos.online",
        "FAKE_GIT_COMMIT": "commit1111",
        "FAKE_GIT_DIRTY": "1",
    }
    res = _run_deploy(repo, env)
    assert res.returncode == 0, res.stderr

    build_json_path = repo / "mobile" / "build" / "pages" / "app" / "build.json"
    assert build_json_path.is_file()
    assert (repo / "mobile" / "build" / "pages" / "app" / "version.json").is_file()
    info = json.loads(build_json_path.read_text(encoding="utf-8"))
    assert info["commit"] == "commit1111"
    assert info["dirty"] is True
    assert info["api_base_url"] == "https://staging.mayos.online"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", info["built_at"])

    # Output headers have staging API; tracked _headers is untouched.
    output_csp = _csp_directives((repo / "mobile" / "build" / "pages" / "_headers").read_text(encoding="utf-8"))
    assert "https://staging.mayos.online" in output_csp["connect-src"]
    assert "https://staging.mayos.online" in output_csp["img-src"]
    assert tracked_headers.read_bytes() == tracked_before

    # 2. Deploy 3 more commits to staging and 1 to main; keep newest 3 per target.
    staging_releases = repo / "mobile" / "build" / "releases" / "staging"
    main_releases = repo / "mobile" / "build" / "releases" / "main"
    os.utime(staging_releases / "commit1111", (1000, 1000))

    prod_res = _run_deploy(
        repo,
        {
            **base_env,
            "PAGES_BRANCH": "main",
            "MAYOS_API_BASE_URL": "https://api.mayos.online",
            "FAKE_GIT_COMMIT": "commit1111",
            "FAKE_GIT_DIRTY": "0",
        },
    )
    assert prod_res.returncode == 0, prod_res.stderr
    os.utime(main_releases / "commit1111", (500, 500))

    for index, commit in enumerate(("commit2222", "commit3333", "commit4444"), start=2):
        next_env = {
            **base_env,
            "PAGES_BRANCH": "staging",
            "MAYOS_API_BASE_URL": "https://staging.mayos.online",
            "FAKE_GIT_COMMIT": commit,
            "FAKE_GIT_DIRTY": "0",
        }
        r = _run_deploy(repo, next_env)
        assert r.returncode == 0, r.stderr
        os.utime(staging_releases / commit, (1000 * index, 1000 * index))

    kept_staging = sorted(entry.name for entry in staging_releases.iterdir() if entry.is_dir())
    kept_main = sorted(entry.name for entry in main_releases.iterdir() if entry.is_dir())
    assert kept_staging == ["commit2222", "commit3333", "commit4444"]
    assert kept_main == ["commit1111"]
    clean_info = json.loads((staging_releases / "commit4444" / "app" / "build.json").read_text(encoding="utf-8"))
    assert clean_info["dirty"] is False


@pytest.mark.parametrize("branch", [None, "main"])
def test_deploy_web_production_refuses_foreign_api_address(tmp_path, branch):
    repo, call_log, base_env = _fake_deploy_workspace(tmp_path)
    env = {**base_env, "MAYOS_API_BASE_URL": "https://staging.mayos.online"}
    if branch is None:
        env.pop("PAGES_BRANCH", None)
    else:
        env["PAGES_BRANCH"] = branch

    res = _run_deploy(repo, env)
    assert res.returncode != 0
    assert "https://api.mayos.online" in res.stderr
    assert "flutter" not in call_log.read_text(encoding="utf-8")


def test_deploy_web_redeploy_refuses_unknown_commit(tmp_path):
    repo, call_log, base_env = _fake_deploy_workspace(tmp_path)

    res = _run_deploy(repo, base_env, "--redeploy", "unknowncommit999")
    assert res.returncode != 0
    assert "unknowncommit999" in res.stderr
    assert call_log.read_text(encoding="utf-8") == ""


def test_deploy_web_redeploy_missing_target_names_targets_that_have_commit(tmp_path):
    repo, call_log, base_env = _fake_deploy_workspace(tmp_path)
    staging_env = {
        **base_env,
        "PAGES_BRANCH": "staging",
        "MAYOS_API_BASE_URL": "https://staging.mayos.online",
        "FAKE_GIT_COMMIT": "sharedcommit99",
        "FAKE_GIT_DIRTY": "0",
    }
    res = _run_deploy(repo, staging_env)
    assert res.returncode == 0, res.stderr

    call_log.write_text("", encoding="utf-8")
    prod_env = {
        **base_env,
        "PAGES_BRANCH": "main",
        "MAYOS_API_BASE_URL": "https://api.mayos.online",
    }
    missing = _run_deploy(repo, prod_env, "--redeploy", "sharedcommit99")
    assert missing.returncode != 0
    assert "sharedcommit99" in missing.stderr
    assert "main" in missing.stderr
    assert "staging" in missing.stderr
    assert call_log.read_text(encoding="utf-8") == ""


def test_deploy_web_keeps_staging_and_production_same_commit_and_redeploy_uses_its_own(tmp_path):
    repo, call_log, base_env = _fake_deploy_workspace(tmp_path)
    prod_env = {
        **base_env,
        "PAGES_BRANCH": "main",
        "MAYOS_API_BASE_URL": "https://api.mayos.online",
        "FAKE_GIT_COMMIT": "prodcommit1234",
        "FAKE_GIT_DIRTY": "0",
    }
    staging_env = {
        **base_env,
        "PAGES_BRANCH": "staging",
        "MAYOS_API_BASE_URL": "https://staging.mayos.online",
        "FAKE_GIT_COMMIT": "prodcommit1234",
        "FAKE_GIT_DIRTY": "0",
    }

    # Build production first, then staging for the exact same commit.
    assert _run_deploy(repo, prod_env).returncode == 0
    assert _run_deploy(repo, staging_env).returncode == 0

    prod_build_json = repo / "mobile" / "build" / "releases" / "main" / "prodcommit1234" / "app" / "build.json"
    staging_build_json = repo / "mobile" / "build" / "releases" / "staging" / "prodcommit1234" / "app" / "build.json"
    assert prod_build_json.is_file()
    assert staging_build_json.is_file()
    assert json.loads(prod_build_json.read_text(encoding="utf-8"))["api_base_url"] == "https://api.mayos.online"
    assert json.loads(staging_build_json.read_text(encoding="utf-8"))["api_base_url"] == "https://staging.mayos.online"

    # Clear build outputs and call log before redeploying to production.
    shutil.rmtree(repo / "mobile" / "build" / "web")
    shutil.rmtree(repo / "mobile" / "build" / "pages")
    call_log.write_text("", encoding="utf-8")

    redeploy = _run_deploy(repo, prod_env, "--redeploy", "prodcommit1234")
    assert redeploy.returncode == 0, redeploy.stderr

    calls = call_log.read_text(encoding="utf-8")
    assert "flutter" not in calls
    assert "workbox-cli" not in calls
    assert "pages deploy build/releases/main/prodcommit1234 --project-name mayos --branch preflight" in calls
    assert "pages deploy build/releases/main/prodcommit1234 --project-name mayos --branch main" in calls
    assert "check_web_build live https://deadbeef.mayos.pages.dev build/releases/main/prodcommit1234/app" in calls


def test_deploy_web_redeploy_refuses_staging_build_placed_under_main(tmp_path):
    repo, call_log, base_env = _fake_deploy_workspace(tmp_path)
    staging_env = {
        **base_env,
        "PAGES_BRANCH": "staging",
        "MAYOS_API_BASE_URL": "https://staging.mayos.online",
        "FAKE_GIT_COMMIT": "tampered123",
        "FAKE_GIT_DIRTY": "0",
    }
    assert _run_deploy(repo, staging_env).returncode == 0

    shutil.copytree(
        repo / "mobile" / "build" / "releases" / "staging" / "tampered123",
        repo / "mobile" / "build" / "releases" / "main" / "tampered123",
    )
    call_log.write_text("", encoding="utf-8")

    prod_env = {**base_env, "PAGES_BRANCH": "main", "MAYOS_API_BASE_URL": "https://api.mayos.online"}
    res = _run_deploy(repo, prod_env, "--redeploy", "tampered123")
    assert res.returncode != 0
    assert "https://staging.mayos.online" in res.stderr
    assert call_log.read_text(encoding="utf-8") == ""


def test_releases_folder_is_gitignored():
    root_ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    mobile_ignore = (ROOT / "mobile" / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "mobile/build/releases/" in root_ignore
    assert "build/" in mobile_ignore
