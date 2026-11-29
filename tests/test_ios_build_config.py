"""The iOS release build (#923): Codemagic config and the build script."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_ios_release.sh"


def test_codemagic_builds_the_bundle_through_the_release_script_without_secrets():
    config = (ROOT / "codemagic.yaml").read_text(encoding="utf-8")
    assert "bundle_identifier: com.mayos.mayosMobile" in config
    assert "bash scripts/build_ios_release.sh" in config
    assert "submit_to_testflight: true" in config
    # The Firebase config carries an API key: written from a secret, never committed.
    assert "GOOGLE_SERVICE_INFO_PLIST_BASE64" in config
    assert "base64 --decode > mobile/ios/Runner/GoogleService-Info.plist" in config
    # Secrets come from Codemagic's encrypted variables, never the repository.
    for marker in ("BEGIN PRIVATE KEY", "ingest.de.sentry.io", "apps.googleusercontent.com"):
        assert marker not in config


def test_ios_releases_are_named_apart_from_android_in_sentry():
    script = SCRIPT.read_text(encoding="utf-8")
    assert 'release="mayos-mobile@${version} (ios)"' in script
    assert "--dart-define=\"SENTRY_ENVIRONMENT=production\"" in script


@pytest.mark.parametrize(("env", "message"), [
    ({}, "GOOGLE_WEB_CLIENT_ID is unset"),
    ({"GOOGLE_WEB_CLIENT_ID": "web"}, "SENTRY_APP_DSN is unset"),
    ({"GOOGLE_WEB_CLIENT_ID": "web", "SENTRY_APP_DSN": "same", "SENTRY_DSN": "same"}, "equals the server"),
])
def test_the_script_refuses_to_build_without_its_values(tmp_path, env, message):
    clean = {key: value for key, value in os.environ.items()
             if key not in ("GOOGLE_WEB_CLIENT_ID", "SENTRY_APP_DSN", "SENTRY_DSN", "POSTHOG_CLIENT_KEY")}
    empty_env_file = tmp_path / "empty.env"
    empty_env_file.write_text("", encoding="utf-8")
    result = subprocess.run(
        ["bash", str(SCRIPT)], capture_output=True, text=True,
        env={**clean, **env, "MAYOS_IOS_ENV": str(empty_env_file)},
    )
    assert result.returncode == 1
    assert message in result.stderr
