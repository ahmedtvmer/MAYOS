"""Production data-root and image build-context contract tests.

Behavioral FastAPI tests at the agreed seam: a temporary directory stands in for
the mounted volume and a real SQLite catalog/ledger is created on it. Register
and login touch only SQLite, so no LLM or external service is involved.

Also pins the build context of the production image (issue #165): catalog pictures
and GIFs are served from R2, and only the seed and curation CSVs ship under
``data/``.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from database.storage import StorageNotReady, storage_status, validate_data_root
from svc.app import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent


def _start_fresh_db(monkeypatch):
    """Reset the process-wide LLM cache; each test builds its own fresh store."""
    from utils import model_downloader as md

    md._llm_instance = None
    md._judge_llm_instance = None
    md._coach_llm_instance = None


@pytest.fixture
def clean_db(monkeypatch):
    _start_fresh_db(monkeypatch)
    yield


def _prepare_env(monkeypatch, data_dir: Path):
    from svc.rate_limit import limiter

    limiter._storage.reset()
    monkeypatch.setenv("MAYOS_DATA_DIR", str(data_dir))
    monkeypatch.delenv("MAYOS_REQUIRE_PERSISTENT_DATA", raising=False)
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-0123456789abcdef")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.delenv("SKIP_LLM_LOAD", raising=False)


def test_missing_mount_rejects_readiness_and_writes(clean_db, monkeypatch, tmp_path):
    missing = tmp_path / "not-mounted"
    _prepare_env(monkeypatch, missing)

    with TestClient(create_app(), raise_server_exceptions=False) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 503
        response = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})

    # A valid-looking request must fail, not silently provision ephemeral state.
    assert response.status_code >= 500
    assert not missing.exists()


def test_mounted_root_persists_account_across_restart(clean_db, monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _prepare_env(monkeypatch, data_dir)

    with TestClient(create_app(), raise_server_exceptions=False) as client:
        created = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
    assert created.status_code == 201
    assert (data_dir / "catalog.db").is_file()
    assert (data_dir / "users" / "alice.db").is_file()

    # Simulate an always-on Machine restart: boot a fresh app against the same
    # mounted root. The account must survive.
    _start_fresh_db(monkeypatch)
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        duplicate = client.post("/auth/register", json={"accept_privacy_policy": True, "trainee_id": "alice", "password": "correct-horse-1"})
        login = client.post("/auth/login", json={"trainee_id": "alice", "password": "correct-horse-1"})
    assert duplicate.status_code == 409
    assert login.status_code == 200


def test_readyz_flips_when_data_root_becomes_unwritable(clean_db, monkeypatch, tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root bypasses directory permissions")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _prepare_env(monkeypatch, data_dir)

    with TestClient(create_app(), raise_server_exceptions=False) as client:
        assert client.get("/readyz").status_code == 200
        data_dir.chmod(0o500)
        try:
            response = client.get("/readyz")
        finally:
            data_dir.chmod(0o700)

    assert response.status_code == 503
    assert response.json()["details"]["storage"] is False
    assert response.json()["details"]["storage_detail"] == "data-dir-not-ready"


def _require_persistent_env(monkeypatch, data_dir: Path):
    monkeypatch.setenv("MAYOS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("MAYOS_REQUIRE_PERSISTENT_DATA", "true")


def test_required_persistent_root_accepts_real_mount(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _require_persistent_env(monkeypatch, data_dir)
    monkeypatch.setattr(os.path, "ismount", lambda path: True)

    assert validate_data_root() == data_dir
    assert storage_status() == (True, "ok")


def test_required_persistent_root_fails_closed_without_mount(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _require_persistent_env(monkeypatch, data_dir)
    monkeypatch.setattr(os.path, "ismount", lambda path: False)

    with pytest.raises(StorageNotReady):
        validate_data_root()
    assert storage_status() == (False, "data-dir-not-ready")


# --------------------------------------------------------------------------
# Build context: media, database state, and raw data stay out (#165)
# --------------------------------------------------------------------------


def _glob_to_regex(pattern: str) -> str:
    """Go `filepath.Match` for a context-relative path: `*`/`?` never cross
    a separator, `**` does."""
    out: list[str] = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**", index):
            out.append(".*")
            index += 2
            continue
        char = pattern[index]
        if char == "*":
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(char))
        index += 1
    return "".join(out)


def _dockerignore_rules(path: Path = REPO_ROOT / ".dockerignore") -> list[tuple[bool, re.Pattern]]:
    """`.dockerignore` as (negated, compiled pattern) pairs, in file order.

    Mirrors how the Docker CLI resolves the build context: rules are matched
    against context-relative paths and the last matching rule wins — modern
    Docker can re-include a path under an excluded parent when a later `!`
    rule matches it (`!data/videos/**`), while a subtree no rule re-includes
    stays out.
    """
    rules: list[tuple[bool, re.Pattern]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        if negated:
            line = line[1:]
        line = line.lstrip("/")
        if line.endswith("/"):
            # `dir/` covers the directory itself and everything inside it.
            compiled = re.escape(line.rstrip("/")) + r"(?:/.*)?"
        else:
            compiled = _glob_to_regex(line.rstrip("/"))
        rules.append((negated, re.compile(compiled + r"\Z")))
    return rules


def _in_build_context(path: str, rules: list[tuple[bool, re.Pattern]]) -> bool:
    """True when the image build would send `path` to `docker build`.

    Walks every prefix from the context root down to the path itself, last
    matching rule wins across the whole walk: a later `!` rule re-includes
    even under an excluded parent, and a prefix no rule re-includes keeps an
    earlier exclusion.
    """
    parts = path.split("/")
    excluded = False
    for depth in range(1, len(parts) + 1):
        prefix = "/".join(parts[:depth])
        for negated, pattern in rules:
            if pattern.match(prefix):
                excluded = not negated
    return not excluded


def test_build_context_excludes_catalog_media_and_ships_required_csvs():
    """R2 serves media; catalog seeding needs its seed and curation CSVs."""
    rules = _dockerignore_rules()

    assert not _in_build_context("data/images/0001-2gPfomN.jpg", rules)
    assert not _in_build_context("data/images/nested/one.jpg", rules)
    assert not _in_build_context("data/videos/0001-2gPfomN.gif", rules)
    assert _in_build_context("data/processed_exercises.csv", rules)
    assert _in_build_context("data/exercise_curation.csv", rules)
    for food_file in ("food_library.csv", "food_portions.csv", "food_curation.csv", "food_recipes.csv", "food_prices.csv", "food_buying.csv"):
        assert _in_build_context(f"data/{food_file}", rules)

    assert not _in_build_context("data/catalog.db", rules)
    assert not _in_build_context("data/exercises.json", rules)
    assert not _in_build_context("data/deletions.db", rules)


def test_build_context_keeps_the_owner_exclusions():
    """docs (beyond the privacy policy), plans, agent tooling and wrangler
    state stay out of the build context, as before issue #161."""
    rules = _dockerignore_rules()

    assert not _in_build_context("docs/DEPLOYMENT.md", rules)
    assert _in_build_context("docs/PRIVACY_POLICY.md", rules)
    assert not _in_build_context("plans/MAYOS_LOGGER_Redesign.md", rules)
    assert not _in_build_context(".claude/worktrees/issue-161/app.py", rules)
    assert not _in_build_context(".wrangler/state.json", rules)
    assert not _in_build_context("mobile/lib/main.dart", rules)
    assert not _in_build_context(".venv/lib/python3.12/site-packages/x.py", rules)


def test_dockerfile_fly_does_not_copy_catalog_media():
    """Fly's image receives media from R2, not from explicit COPY steps."""
    dockerfile = (REPO_ROOT / "Dockerfile.fly").read_text(encoding="utf-8")

    assert not re.search(r"^COPY data/images(?:\s|$)", dockerfile, re.M)
    assert not re.search(r"^COPY data/videos(?:\s|$)", dockerfile, re.M)
    assert re.search(r"^COPY \. \.$", dockerfile, re.M)
    assert re.search(r"^COPY data/processed_exercises\.csv ", dockerfile, re.M)
    assert re.search(r"^COPY data/exercise_curation\.csv ", dockerfile, re.M)
    for food_file in ("food_library.csv", "food_portions.csv", "food_curation.csv", "food_recipes.csv", "food_prices.csv", "food_buying.csv"):
        assert re.search(rf"^COPY data/{re.escape(food_file)} ", dockerfile, re.M)


def test_real_checkout_catalog_media_are_excluded_from_the_context():
    """Gitignored media stays excluded when present in an operator checkout."""
    rules = _dockerignore_rules()
    media = [
        entry
        for directory in (REPO_ROOT / "data" / "images", REPO_ROOT / "data" / "videos")
        if directory.is_dir()
        for entry in directory.rglob("*")
        if entry.is_file()
    ]
    if not media:
        pytest.skip("data/images and data/videos are not present in this checkout")

    files = media
    assert files
    for file in files:
        relative = file.relative_to(REPO_ROOT).as_posix()
        assert not _in_build_context(relative, rules), relative


def test_every_tracked_data_file_has_dockerignore_allow_rule_1179():
    """Every Git-tracked file under data/ must have an explicit !data/ rule (#1179)."""
    if shutil.which("git") is None:
        pytest.skip("git is not available in this test environment")
    tracked_result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "data"],
        text=True,
        capture_output=True,
        check=False,
    )
    if tracked_result.returncode != 0:
        pytest.skip(f"git repository metadata is unavailable: {tracked_result.stderr.strip()}")
    tracked = [line.strip() for line in tracked_result.stdout.splitlines() if line.strip()]
    assert tracked, "expected tracked files under data/"

    allow_rules = {
        line.strip()
        for line in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("!data/")
    }
    missing = [path for path in tracked if f"!{path}" not in allow_rules]
    assert not missing, f"tracked data files missing !data/ rules in .dockerignore: {missing}"


@pytest.mark.parametrize("failure_mode", ["missing", "invalid_json", "invalid_schema"])
def test_readyz_returns_503_when_meal_combinations_missing_or_invalid_1179(
    clean_db, monkeypatch, tmp_path, failure_mode
):
    import core.meal_combinations as mc
    from svc import app as api

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _prepare_env(monkeypatch, data_dir)
    monkeypatch.setenv("MEAL_COMBINATIONS_ENABLED", "1")
    if failure_mode == "missing":
        bad_path = tmp_path / "missing_meal_combinations.json"
    elif failure_mode == "invalid_json":
        bad_path = tmp_path / "bad_meal_combinations.json"
        bad_path.write_text("{not-json", encoding="utf-8")
    else:
        bad_path = tmp_path / "empty_meal_combinations.json"
        bad_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(mc, "COMBINATIONS_PATH", bad_path)
    mc.load_meal_combinations.cache_clear()
    try:
        with TestClient(create_app(), raise_server_exceptions=False) as client:
            assert client.get("/healthz").status_code == 200
            response = client.get("/readyz")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "not_ready"
        assert body["details"]["meal_combinations"] is False
    finally:
        mc.load_meal_combinations.cache_clear()
        api._ready["meal_combinations"] = True


def test_readyz_returns_200_when_meal_combinations_disabled_1179(clean_db, monkeypatch, tmp_path):
    import core.meal_combinations as mc

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _prepare_env(monkeypatch, data_dir)
    monkeypatch.setenv("MEAL_COMBINATIONS_ENABLED", "0")
    monkeypatch.setattr(mc, "COMBINATIONS_PATH", tmp_path / "missing_meal_combinations.json")
    mc.load_meal_combinations.cache_clear()
    try:
        with TestClient(create_app(), raise_server_exceptions=False) as client:
            response = client.get("/readyz")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ready"
        assert body["details"]["meal_combinations"] is True
    finally:
        mc.load_meal_combinations.cache_clear()


def test_readyz_returns_200_with_real_meal_combinations_file_1179(clean_db, monkeypatch, tmp_path):
    import core.meal_combinations as mc

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _prepare_env(monkeypatch, data_dir)
    monkeypatch.delenv("MEAL_COMBINATIONS_ENABLED", raising=False)
    mc.load_meal_combinations.cache_clear()
    try:
        with TestClient(create_app(), raise_server_exceptions=False) as client:
            response = client.get("/readyz")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ready"
        assert body["details"]["meal_combinations"] is True
    finally:
        mc.load_meal_combinations.cache_clear()
