import os
import json
import shutil
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[1] / "deploy" / "deploy_server.sh"


def test_remote_bash_preserves_empty_and_spaced_arguments(tmp_path):
    stub = tmp_path / "ssh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        "shift\n"
        "command=\"$*\"\n"
        "exec bash -c \"$command\"\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{tmp_path}{os.pathsep}{env.get('PATH', '')}"
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; ssh_target=selftest; remote_bash "" "two words"', "test", str(SCRIPT)],
        input='printf "%s\\n" "$#" "$1" "$2"\n',
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["2", "", "two words"]
    # The old `bash -s -- "${remote_args[@]}"` expansion loses the empty value
    # when ssh joins its arguments into the remote command string.


def _run_deploy_release(tmp_path, readiness_result, *, build_result=0, current_tag=""):
    log = tmp_path / "calls.log"
    harness = r'''
source "$1"
log="$2"
current_tag="${CURRENT_TAG:-}"
record() { printf '%s\n' "$1" >> "$log"; }
upload_build_input() { record upload_build_input; }
set_image_tag() { record set_image_tag; }
build_image() { record build_image; return "${BUILD_RESULT:-0}"; }
compose_up() { record compose_up; }
ensure_running_history() { record ensure_running_history; }
check_readiness() { record check_readiness; return "$READINESS_RESULT"; }
start_companion_services() { record start_companion_services; }
remember_image() { record remember_image; }
prune_images() { record prune_images; }
prune_build_cache_and_report_disk() { record prune_build_cache_and_report_disk; }
restore_previous_after_failure() { record restore_previous_after_failure; }
deploy_release fakecommit faketag
'''
    env = os.environ.copy()
    env["READINESS_RESULT"] = str(readiness_result)
    env["BUILD_RESULT"] = str(build_result)
    env["CURRENT_TAG"] = current_tag
    return subprocess.run(
        ["bash", "-c", harness, "test", str(SCRIPT), str(log)],
        text=True,
        capture_output=True,
        env=env,
        check=False,
    ), log


def test_companion_services_start_after_successful_readiness(tmp_path):
    result, log = _run_deploy_release(tmp_path, 0)
    assert result.returncode == 0, result.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert calls.index("check_readiness") < calls.index("start_companion_services")
    assert calls.index("start_companion_services") < calls.index("remember_image")


def test_companion_services_do_not_start_when_readiness_fails(tmp_path):
    result, log = _run_deploy_release(tmp_path, 1)
    assert result.returncode == 0, result.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert "restore_previous_after_failure" in calls
    assert "start_companion_services" not in calls


def _run_litestream_config_check(tmp_path, deployed_sha, running_sha, config_source=None):
    mounted_config = tmp_path / "mounted config.yml"
    mounted_config.write_text("dbs: []\n", encoding="utf-8")
    if config_source is None:
        config_source = _bash_path(mounted_config)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        "#!/usr/bin/env bash\n"
        "if [[ \"$1\" == compose && \" $* \" == *' ps -q litestream '* ]]; then printf 'litestream-container\\n'; exit 0; fi\n"
        "if [[ \"$1\" == compose ]]; then printf '%s\\n' \"$*\" >> \"$DOCKER_LOG\"; "
        "[[ \" $* \" != *\" ${FAILING_SERVICE:-none} \"* ]]; exit; fi\n"
        "if [[ \"$1\" == inspect && \"$2\" == -f ]]; then printf '%s\\n' \"$CONFIG_SOURCE\"; exit 0; fi\n"
        "if [[ \"$1\" == exec ]]; then printf '%s  /etc/litestream.yml\\n' \"$RUNNING_SHA\"; exit 0; fi\n"
        "exit 2\n",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    sudo = bin_dir / "sudo"
    sudo.write_text("#!/usr/bin/env bash\nexec \"$@\"\n", encoding="utf-8")
    sudo.chmod(0o755)
    sha256sum = bin_dir / "sha256sum"
    sha256sum.write_text(
        "#!/usr/bin/env bash\n"
        "printf '%s\\n' \"$1\" >> \"$SHA256_LOG\"\n"
        "printf '%s  %s\\n' \"$DEPLOYED_SHA\" \"$1\"\n",
        encoding="utf-8",
    )
    sha256sum.chmod(0o755)
    log = tmp_path / "docker.log"
    env = os.environ.copy()
    env.update({
        "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
        "DEPLOYED_SHA": deployed_sha,
        "RUNNING_SHA": running_sha,
        "DOCKER_LOG": str(log),
        "CONFIG_SOURCE": config_source,
        "SHA256_LOG": str(tmp_path / "sha256.log"),
    })
    return subprocess.run(
        ["bash", "-c", 'source "$1"; server_pull_mode=1; start_companion_services', "test", str(SCRIPT)],
        text=True, capture_output=True, env=env, check=False,
    ), log


def test_litestream_config_unchanged_does_not_recreate(tmp_path):
    result, log = _run_litestream_config_check(tmp_path, "same", "same")
    assert result.returncode == 0, result.stderr
    assert "Litestream config unchanged" in result.stdout
    assert "--force-recreate" not in log.read_text(encoding="utf-8")


def test_litestream_config_change_recreates_container_and_prints_message(tmp_path):
    result, log = _run_litestream_config_check(tmp_path, "deployed", "running")
    assert result.returncode == 0, result.stderr
    assert "Litestream config changed; restarted litestream" in result.stdout
    assert "--force-recreate" in log.read_text(encoding="utf-8")
    assert (tmp_path / "sha256.log").read_text(encoding="utf-8").splitlines() == [
        _bash_path(tmp_path / "mounted config.yml")
    ]


def test_backup_watcher_that_does_not_start_never_fails_a_deploy(tmp_path, monkeypatch):
    monkeypatch.setenv("FAILING_SERVICE", "backup-watcher")
    result, log = _run_litestream_config_check(tmp_path, "same", "same")
    assert result.returncode == 0, result.stderr
    assert "the backup watcher did not start" in result.stderr
    assert "Litestream config unchanged" in result.stdout
    assert "--no-deps backup-watcher" in log.read_text(encoding="utf-8")


@pytest.mark.parametrize("mount_source", ["", "missing", "directory"])
def test_litestream_missing_or_unreadable_config_mount_recreates_container(tmp_path, mount_source):
    # Regression #600: an absent mount or non-file must not abort deploy under set -e.
    config_source = "" if not mount_source else _bash_path(tmp_path / mount_source)
    if mount_source == "directory":
        (tmp_path / mount_source).mkdir()
    result, log = _run_litestream_config_check(tmp_path, "same", "same", config_source)
    assert result.returncode == 0, result.stderr
    assert "config mount source is missing or unreadable; restarted litestream" in result.stdout
    assert "--force-recreate" in log.read_text(encoding="utf-8")
    assert not (tmp_path / "sha256.log").exists()


def _verify_checks(tmp_path, payload, required="First|Second", curl_fails=False):
    curl = tmp_path / "curl"
    curl.write_text("#!/usr/bin/env bash\n" + ("exit 22\n" if curl_fails else f"printf '%s' '{payload}'\n"), encoding="utf-8")
    curl.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{tmp_path}{os.pathsep}{env.get('PATH', '')}"
    env["MAYOS_REQUIRED_CHECKS"] = required
    return subprocess.run(
        ["bash", "-c", 'source "$1"; verify_required_checks abc123', "test", str(SCRIPT)],
        text=True, capture_output=True, env=env, check=False,
    )


def test_server_pull_requires_each_named_successful_check(tmp_path):
    payload = '{"check_runs":[{"name":"First","status":"completed","conclusion":"success"},{"name":"Second","status":"completed","conclusion":"success"}]}'
    result = _verify_checks(tmp_path, payload)
    assert result.returncode == 0, result.stderr


def test_server_pull_refuses_missing_pending_and_failed_checks(tmp_path):
    for run in (
        '{"check_runs":[{"name":"First","status":"completed","conclusion":"success"}]}',
        '{"check_runs":[{"name":"First","status":"completed","conclusion":"success"},{"name":"Second","status":"in_progress","conclusion":null}]}',
        '{"check_runs":[{"name":"First","status":"completed","conclusion":"success"},{"name":"Second","status":"completed","conclusion":"failure"}]}',
    ):
        result = _verify_checks(tmp_path, run)
        assert result.returncode != 0
        assert "Second" in result.stdout


def test_server_pull_refuses_github_api_errors(tmp_path):
    result = _verify_checks(tmp_path, "", curl_fails=True)
    assert result.returncode != 0
    assert "GitHub check-runs API failed" in result.stdout


def test_server_pull_names_a_redirect_instead_of_a_missing_check(tmp_path):
    result = _verify_checks(tmp_path, '{"message":"Moved Permanently","url":"https://api.github.com/repositories/1"}')
    assert result.returncode != 0
    assert "GitHub did not return check runs" in result.stdout
    assert "Moved Permanently" in result.stdout


def test_deploy_files_use_the_current_repository_name():
    root = SCRIPT.parent.parent
    for path in (*(root / "deploy").rglob("*"), root / "docs" / "DEPLOYMENT.md"):
        if path.is_file():
            assert "ahmedtvmer/MYOS" not in path.read_text(encoding="utf-8", errors="replace"), path


def test_server_pull_refuses_malformed_commit_before_fetch(tmp_path):
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; server_checkout=/unused; verify_pull_commit not-a-sha', "test", str(SCRIPT)],
        text=True, capture_output=True, check=False,
    )
    assert result.returncode != 0
    assert "commit must be a lowercase hexadecimal SHA" in result.stdout


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def _bash_path(path):
    value = str(path)
    if len(value) > 2 and value[1:3] == ":\\":
        return "/" + value[0].lower() + value[2:].replace("\\", "/")
    return value


def _pull_fixture(tmp_path, *, inputs=True, checks=None):
    if shutil.which("git") is None:
        pytest.skip("Server pull integration requires git; the production API image does not include it")
    origin = tmp_path / "origin"
    work = tmp_path / "work"
    root = tmp_path / "server"
    (work / "data").mkdir(parents=True)
    (work / "data" / ".gitkeep").write_text("\n", encoding="utf-8")
    (work / "deploy").mkdir()
    (work / "deploy" / "compose.server.yaml").write_text("services: {}\n", encoding="utf-8")
    (work / "deploy" / "litestream.yml").write_text("dbs: []\n", encoding="utf-8")
    (work / "deploy" / "deploy_server.sh").write_bytes(SCRIPT.read_bytes())
    guard = SCRIPT.parent / "rollback_guard.py"
    (work / "deploy" / "rollback_guard.py").write_bytes(guard.read_bytes())
    subprocess.run(["git", "init", "--bare", "--initial-branch=master", str(origin)], check=True, capture_output=True)
    subprocess.run(["git", "init", "--initial-branch=master", str(work)], check=True, capture_output=True)
    _git(work, "config", "user.email", "test@example.invalid")
    _git(work, "config", "user.name", "Test")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "master commit")
    master_sha = _git(work, "rev-parse", "HEAD")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "push", "-u", "origin", "master")
    _git(work, "checkout", "-b", "side")
    (work / "side.txt").write_text("side\n", encoding="utf-8")
    _git(work, "add", "side.txt")
    _git(work, "commit", "-m", "side commit")
    side_sha = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "origin", "side")
    _git(work, "checkout", "master")
    _git(work, "clone", str(origin), str(root / "src"))

    inputs_dir = root / "inputs"
    if inputs:
        inputs_dir.mkdir(parents=True)
        for name in ("processed_exercises.csv", "food_library.csv", "food_portions.csv"):
            (inputs_dir / name).write_text("fixture\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text(
        "#!/usr/bin/env bash\n"
        f"if [[ \"$*\" == *'?per_page=100'* ]]; then printf '%s' '{json.dumps({'check_runs': checks if checks is not None else [{'id': 1, 'name': 'Unit, Concurrency & Telemetry Tests', 'status': 'completed', 'conclusion': 'success'}, {'id': 2, 'name': 'Production Image Smoke Test', 'status': 'completed', 'conclusion': 'success'}]})}'; else printf 'ready'; fi\n",
        encoding="utf-8",
    )
    (bin_dir / "sudo").write_text("#!/usr/bin/env bash\nexec \"$@\"\n", encoding="utf-8")
    (bin_dir / "docker").write_text(
        "#!/usr/bin/env bash\n"
        "if [[ \"$1\" == compose ]]; then printf '%s\\n' \"$*\" >> \"$MAYOS_SERVER_ROOT/docker.log\"; if [[ \" $* \" == *' ps -q litestream '* ]]; then printf 'litestream-container\\n'; fi; if [[ \" $* \" == *' ps -q api '* ]]; then printf 'api-container\\n'; fi; exit 0; fi\n"
        "if [[ \"$1\" == ps ]]; then if [[ -s \"$MAYOS_SERVER_ROOT/app/deploy/.image.env\" ]]; then printf 'container\\n'; fi; exit 0; fi\n"
        "if [[ \"$1\" == inspect && \"$2\" == --format ]]; then tag=$(sed -n 's/^MAYOS_IMAGE_TAG=//p' \"$MAYOS_SERVER_ROOT/app/deploy/.image.env\"); printf 'mayos-api:%s\\n' \"$tag\"; exit 0; fi\n"
        # The settle check (#842) reads the API container's state and restart count.
        "if [[ \"$1\" == inspect && \"$2\" == -f && \"$3\" == *State.Running*RestartCount* ]]; then printf 'true 0\\n'; exit 0; fi\n"
        "if [[ \"$1\" == inspect && \"$2\" == -f && \"$3\" == *RestartCount* ]]; then printf '0\\n'; exit 0; fi\n"
        "if [[ \"$1\" == inspect && \"$2\" == -f ]]; then printf '%s/src/deploy/litestream.yml\\n' \"$MAYOS_SERVER_ROOT\"; exit 0; fi\n"
        "if [[ \"$1\" == image && \"$2\" == inspect ]]; then exit 1; fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    (bin_dir / "df").write_text(
        "#!/usr/bin/env bash\n"
        "if [[ \"$1\" == -B1 ]]; then printf 'Avail\\n9000000000\\n'; else printf 'Filesystem Size Used Avail Use%% Mounted on\\ntest 10G 1G 9G 10%% /\\n'; fi\n",
        encoding="utf-8",
    )
    for executable in bin_dir.iterdir():
        executable.chmod(0o755)
    return root, master_sha, side_sha, origin, bin_dir


def _run_pull(tmp_path, root, bin_dir, commit):
    env = os.environ.copy()
    env.update({
        "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
        "MAYOS_SERVER_ROOT": _bash_path(root),
        "MAYOS_PUBLIC_REPO_URL": _bash_path(tmp_path / "origin"),
        "MAYOS_REQUIRED_CHECKS": "Unit, Concurrency & Telemetry Tests|Production Image Smoke Test",
        "MAYOS_READY_SETTLE_SECONDS": "0",
    })
    return subprocess.run(["bash", str(SCRIPT), "pull", commit], text=True, capture_output=True, env=env, check=False)


def test_pull_deploy_refuses_unknown_commit_end_to_end(tmp_path):
    root, _, _, _, bin_dir = _pull_fixture(tmp_path)
    result = _run_pull(tmp_path, root, bin_dir, "0" * 40)
    assert result.returncode != 0
    assert "Deployment refused: unknown commit" in result.stdout


def test_pull_deploy_refuses_commit_outside_master_end_to_end(tmp_path):
    root, _, side_sha, _, bin_dir = _pull_fixture(tmp_path)
    result = _run_pull(tmp_path, root, bin_dir, side_sha)
    assert result.returncode != 0
    assert "not reachable from origin/master" in result.stdout


def test_pull_deploy_refuses_latest_failed_check_end_to_end(tmp_path):
    checks = [
        {"id": 10, "name": "Unit, Concurrency & Telemetry Tests", "status": "completed", "conclusion": "success"},
        {"id": 11, "name": "Unit, Concurrency & Telemetry Tests", "status": "completed", "conclusion": "failure"},
        {"id": 12, "name": "Production Image Smoke Test", "status": "completed", "conclusion": "success"},
    ]
    root, master_sha, _, _, bin_dir = _pull_fixture(tmp_path, checks=checks)
    result = _run_pull(tmp_path, root, bin_dir, master_sha)
    assert result.returncode != 0
    assert "required check 'Unit, Concurrency & Telemetry Tests'" in result.stdout


def test_pull_deploy_refuses_missing_server_input_end_to_end(tmp_path):
    root, master_sha, _, _, bin_dir = _pull_fixture(tmp_path, inputs=False)
    result = _run_pull(tmp_path, root, bin_dir, master_sha)
    assert result.returncode != 0
    assert "required server input missing" in result.stdout


def test_pull_deploy_refuses_unexpected_untracked_checkout_file(tmp_path):
    root, master_sha, _, _, bin_dir = _pull_fixture(tmp_path)
    (root / "src" / "unexpected.txt").write_text("unexpected\n", encoding="utf-8")
    result = _run_pull(tmp_path, root, bin_dir, master_sha)
    assert result.returncode != 0
    assert "checkout is dirty or does not match verified commit" in result.stdout


def test_pull_deploy_refuses_when_deploy_lock_is_held(tmp_path):
    root, master_sha, _, _, bin_dir = _pull_fixture(tmp_path)
    state = root / "state"
    state.mkdir()
    lock_file = state / "deploy.lock"
    holder = subprocess.Popen(["bash", "-c", 'flock "$1" sleep 30', "test", _bash_path(lock_file)])
    try:
        result = _run_pull(tmp_path, root, bin_dir, master_sha)
    finally:
        holder.terminate()
        holder.wait(timeout=5)
    assert result.returncode != 0
    assert "another deployment is running" in result.stdout


def test_pull_deploy_uses_shared_image_env_and_status_reads_deployed_tag(tmp_path):
    root, master_sha, _, _, bin_dir = _pull_fixture(tmp_path)
    result = _run_pull(tmp_path, root, bin_dir, master_sha)
    assert result.returncode == 0, result.stdout + result.stderr
    image_env = root / "app" / "deploy" / ".image.env"
    tag_line = image_env.read_text(encoding="utf-8").strip()
    assert tag_line.startswith("MAYOS_IMAGE_TAG=")
    compose_calls = (root / "docker.log").read_text(encoding="utf-8")
    assert f"--env-file {_bash_path(image_env)}" in compose_calls
    assert "/src/deploy/compose.server.yaml" in compose_calls

    env = os.environ.copy()
    env.update({"PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}", "MAYOS_SERVER_ROOT": _bash_path(root)})
    status = subprocess.run(
        ["bash", "-c", 'source "$1"; server_pull_mode=1; ssh_target=; current_tag="$(running_tag)"; printf "Current API image: %s\\n" "$current_tag"', "test", str(SCRIPT)],
        text=True, capture_output=True, env=env, check=False,
    )
    assert status.returncode == 0, status.stderr
    assert f"Current API image: {tag_line.split('=', 1)[1]}" in status.stdout


def _run_queue_request(tmp_path, contents, deploy_body=None):
    queue = tmp_path / "queue"
    requests = queue / "requests"
    results = queue / "results"
    requests.mkdir(parents=True)
    results.mkdir()
    (requests / "req_1.request").write_text(contents, encoding="utf-8")
    deploy_script = tmp_path / "deploy_stub.sh"
    if deploy_body is not None:
        deploy_script.write_text(deploy_body, encoding="utf-8")
        deploy_script.chmod(0o755)
    env = os.environ.copy()
    env.update({
        "MAYOS_DEPLOY_QUEUE_ROOT": str(queue),
        "MAYOS_DEPLOY_REQUESTS_DIR": str(requests),
        "MAYOS_DEPLOY_RESULTS_DIR": str(results),
        "MAYOS_DEPLOY_SCRIPT": str(deploy_script),
        "MAYOS_DEPLOY_QUEUE_WORK_DIR": str(tmp_path / "work"),
    })
    runner = Path(__file__).parents[1] / "deploy" / "deploy_queue_runner.sh"
    result = subprocess.run(["bash", str(runner)], text=True, capture_output=True, env=env, check=False)
    return result, (results / "req_1.result").read_text(encoding="utf-8")


def test_deploy_queue_runs_one_valid_request(tmp_path):
    sha = "a" * 40
    result, output = _run_queue_request(
        tmp_path, f"req_1\n{sha}\n", "#!/usr/bin/env bash\nprintf 'Deployment result: ready (%s)\\n' \"$2\"\n",
    )
    assert result.returncode == 0, result.stderr
    assert f"commit: {sha}" in output
    assert "outcome: ready" in output


def test_deploy_queue_rejects_malformed_request_without_running_deploy(tmp_path):
    marker = tmp_path / "ran"
    result, output = _run_queue_request(
        tmp_path, "req_1\nABC\nextra\n",
        f"#!/usr/bin/env bash\ntouch '{marker}'\nexit 0\n",
    )
    assert result.returncode == 0
    assert "outcome: refused:" in output
    assert "exactly two lines" in output
    assert not marker.exists()


def test_deploy_queue_records_refused_deploy(tmp_path):
    sha = "b" * 40
    result, output = _run_queue_request(
        tmp_path, f"req_1\n{sha}\n",
        "#!/usr/bin/env bash\nprintf 'Deployment refused: checks are not green\\n'\nexit 1\n",
    )
    assert result.returncode == 0
    assert f"commit: {sha}" in output
    assert "outcome: refused: checks are not green" in output
    assert "checks are not green" in output


def test_deploy_queue_records_missing_deploy_script(tmp_path):
    sha = "c" * 40
    result, output = _run_queue_request(tmp_path, f"req_1\n{sha}\n")
    assert result.returncode == 0
    assert f"commit: {sha}" in output
    assert "outcome: refused: deploy script not found at" in output



def _run_readiness(tmp_path, *, state_after, container_after="c1", readyz_after_ok=True):
    """Runs check_readiness locally with docker stubs (#842)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        "#!/usr/bin/env bash\n"
        "count_file=\"$STUB_DIR/$1-${*: -1}.count\"\n"
        "if [[ \"$1\" == compose && \" $* \" == *' ps -q api '* ]]; then\n"
        "  n=$(( $(cat \"$STUB_DIR/ps.count\" 2>/dev/null || echo 0) + 1 )); echo $n > \"$STUB_DIR/ps.count\"\n"
        "  if (( n == 1 )); then echo c1; else echo \"$CONTAINER_AFTER\"; fi; exit 0\n"
        "fi\n"
        "if [[ \"$1\" == compose && \" $* \" == *' exec '* ]]; then\n"
        "  n=$(( $(cat \"$STUB_DIR/exec.count\" 2>/dev/null || echo 0) + 1 )); echo $n > \"$STUB_DIR/exec.count\"\n"
        "  if (( n == 1 )) || [[ \"$READYZ_AFTER_OK\" == 1 ]]; then echo '{\"status\":\"ready\"}'; exit 0; fi\n"
        "  echo 'connection refused'; exit 7\n"
        "fi\n"
        "if [[ \"$1\" == compose && \" $* \" == *' logs '* ]]; then echo \"TypeError: Unknown option 'send_default_pii'\"; exit 0; fi\n"
        "if [[ \"$1\" == inspect && \"$3\" == '{{.RestartCount}}' ]]; then echo 0; exit 0; fi\n"
        "if [[ \"$1\" == inspect ]]; then echo \"$STATE_AFTER\"; exit 0; fi\n"
        "exit 2\n",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    sudo = bin_dir / "sudo"
    sudo.write_text("#!/usr/bin/env bash\nexec \"$@\"\n", encoding="utf-8")
    sudo.chmod(0o755)
    env = os.environ.copy()
    env.update({
        "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
        "STUB_DIR": str(tmp_path),
        "STATE_AFTER": state_after,
        "CONTAINER_AFTER": container_after,
        "READYZ_AFTER_OK": "1" if readyz_after_ok else "0",
        "MAYOS_READY_SETTLE_SECONDS": "0",
    })
    return subprocess.run(
        ["bash", "-c", 'source "$1"; server_pull_mode=1; check_readiness', "test", str(SCRIPT)],
        text=True, capture_output=True, env=env, check=False,
    )


def test_readiness_passes_when_the_same_container_stays_up_842(tmp_path):
    result = _run_readiness(tmp_path, state_after="true 0")
    assert result.returncode == 0, result.stderr
    assert '{"status":"ready"}' in result.stdout


@pytest.mark.parametrize(("case", "kwargs"), [
    # The 2026-11-23 outage: answered once, then crash-looped.
    ("restarted", {"state_after": "true 1"}),
    ("stopped", {"state_after": "false 0"}),
    ("replaced", {"state_after": "true 0", "container_after": "c2"}),
    ("stopped answering", {"state_after": "true 0", "readyz_after_ok": False}),
])
def test_readiness_fails_when_the_api_does_not_stay_up_842(tmp_path, case, kwargs):
    result = _run_readiness(tmp_path, **kwargs)
    assert result.returncode == 1, (case, result.stdout)
    assert "did not stay up" in result.stderr
    # The operator sees why without opening the logs.
    assert "send_default_pii" in result.stderr



def test_a_failed_start_up_check_keeps_the_running_image_842(tmp_path):
    result, log = _run_deploy_release(tmp_path, 0, build_result=1, current_tag="be016f216590")
    calls = log.read_text(encoding="utf-8").splitlines()
    assert result.returncode != 0
    assert "failed its start-up check" in result.stderr
    # The new image is never started, and the tag points back at the running one.
    assert "compose_up" not in calls and "check_readiness" not in calls
    assert calls.count("set_image_tag") == 2


def test_the_start_up_check_imports_the_app_in_the_new_image_842():
    script = SCRIPT.read_text(encoding="utf-8")
    build = script[script.index("build_image() {"):script.index("\n}\n", script.index("build_image() {"))]
    assert "run --rm --no-deps -T --entrypoint python api -c 'import svc.app'" in build
    assert "up -d" not in build


def test_build_data_rsync_filters_includes_every_dockerignore_data_file_1179():
    repo_root = SCRIPT.parent.parent
    expected_names = [
        line.removeprefix("!data/")
        for line in (repo_root / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.startswith("!data/")
    ]
    assert "meal_combinations.json" in expected_names

    result = subprocess.run(
        ["bash", "-c", 'source "$1"; repo_root="$2"; build_data_rsync_filters', "test", str(SCRIPT), _bash_path(repo_root)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == "--filter=+ /data/"
    assert lines[-1] == "--filter=- /data/***"
    assert lines[1:-1] == [f"--filter=+ /data/{name}" for name in expected_names]


def test_upload_build_input_stops_before_rsync_when_listed_data_file_is_missing_1179(tmp_path):
    (tmp_path / ".dockerignore").write_text(
        "data/*\n!data/food_curation.csv\n!data/meal_combinations.json\n",
        encoding="utf-8",
    )
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "food_curation.csv").write_text("id\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    rsync_marker = tmp_path / "rsync_ran"
    rsync_stub = bin_dir / "rsync"
    rsync_stub.write_text(f"#!/usr/bin/env bash\ntouch '{_bash_path(rsync_marker)}'\n", encoding="utf-8")
    rsync_stub.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"

    result = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; repo_root="$2"; ssh_target=selftest; upload_build_input /tmp/dest',
            "test",
            str(SCRIPT),
            _bash_path(tmp_path),
        ],
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    assert result.returncode != 0
    assert "meal_combinations.json" in result.stderr
    assert not rsync_marker.exists()


def test_build_data_rsync_filters_handles_crlf_dockerignore_1179(tmp_path):
    (tmp_path / ".dockerignore").write_bytes(
        b"data/*\r\n!data/meal_combinations.json\r\n!data/food_curation.csv\r\n"
    )
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; repo_root="$2"; build_data_rsync_filters', "test", str(SCRIPT), _bash_path(tmp_path)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "--filter=+ /data/",
        "--filter=+ /data/meal_combinations.json",
        "--filter=+ /data/food_curation.csv",
        "--filter=- /data/***",
    ]


@pytest.mark.parametrize("bad_rule", ["!data/../x", "!data/sub/x", "!data/", "!data/..", "!data/bad name.csv"])
def test_build_data_rsync_filters_refuses_invalid_data_rules_1179(tmp_path, bad_rule):
    (tmp_path / ".dockerignore").write_text(f"data/*\n{bad_rule}\n", encoding="utf-8")
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; repo_root="$2"; build_data_rsync_filters', "test", str(SCRIPT), _bash_path(tmp_path)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "invalid !data/ rule" in result.stderr


def test_build_data_rsync_filters_refuses_empty_data_list_1179(tmp_path):
    (tmp_path / ".dockerignore").write_text("data/*\n", encoding="utf-8")
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; repo_root="$2"; build_data_rsync_filters', "test", str(SCRIPT), _bash_path(tmp_path)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "no !data/ rules" in result.stderr


def test_upload_build_input_stops_inside_condition_on_invalid_data_rule_1179(tmp_path):
    (tmp_path / ".dockerignore").write_text("data/*\n!data/../escape\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    rsync_marker = tmp_path / "rsync_ran"
    rsync_stub = bin_dir / "rsync"
    rsync_stub.write_text(f"#!/usr/bin/env bash\ntouch '{_bash_path(rsync_marker)}'\n", encoding="utf-8")
    rsync_stub.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"

    result = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; repo_root="$2"; ssh_target=selftest; if upload_build_input /tmp/dest; then echo CONTINUED; fi',
            "test",
            str(SCRIPT),
            _bash_path(tmp_path),
        ],
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    assert "CONTINUED" not in result.stdout
    assert "invalid !data/ rule" in result.stderr
    assert not rsync_marker.exists()


_API_LOG = """\
2026-12-29T04:17:05.1Z INFO: GET /healthz 200
2026-12-29T04:17:05.2Z [STALL_RECORDER] kind=process pause lateness=1.36s
2026-12-29T04:17:05.2Z   thread="MainThread" (event_loop):
2026-12-29T04:17:05.2Z     uvicorn/main.py:666:run
2026-12-29T04:17:05.3Z chat of a Player
2026-12-29T04:17:05.4Z   indented, but not part of a record
2026-12-29T04:18:05.1Z [STALL_RECORDER] kind=loop_stall_end total_duration=1.40s
"""


def _run_compose_up(tmp_path, log=_API_LOG, *, logs_fail=False, saved_before=0):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "api.log").write_text(log, encoding="utf-8")
    saved_dir = tmp_path / "state" / "freeze-logs"
    saved_dir.mkdir(parents=True)
    for number in range(saved_before):
        old = saved_dir / f"stall-recorder-abcdef1-{number:02}.log"
        old.write_text("old", encoding="utf-8")
        os.utime(old, (1000 + number, 1000 + number))
    (bin_dir / "sudo").write_text("#!/usr/bin/env bash\nexec \"$@\"\n", encoding="utf-8")
    (bin_dir / "docker").write_text(
        "#!/usr/bin/env bash\n"
        "printf '%s\\n' \"$1\" >> \"$CALLS\"\n"
        "case \"$1\" in\n"
        "  ps) echo c1 ;;\n"
        "  inspect) echo mayos-api:18384a1cbfd2 ;;\n"
        "  logs) [[ \"$LOGS_FAIL\" == 0 ]] || exit 1; cat \"$API_LOG\" >&2 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)
    calls = tmp_path / "calls"
    env = os.environ | {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "MAYOS_SERVER_STATE": _bash_path(tmp_path / "state"),
        "API_LOG": _bash_path(tmp_path / "api.log"),
        "CALLS": _bash_path(calls),
        "LOGS_FAIL": str(int(logs_fail)),
    }
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; server_pull_mode=1; compose_up', "test", str(SCRIPT)],
        text=True, capture_output=True, env=env, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert calls.read_text(encoding="utf-8").splitlines()[-1] == "compose"
    return result, sorted(saved_dir.iterdir())


def test_a_swap_first_saves_the_freeze_records_and_nothing_else_1134(tmp_path):
    result, [saved] = _run_compose_up(tmp_path)
    assert saved.name.startswith("stall-recorder-18384a1cbfd2-")
    lines = _API_LOG.splitlines(keepends=True)
    assert saved.read_text(encoding="utf-8") == "".join([*lines[1:4], lines[6]])
    assert "Saved freeze records" in result.stdout


def test_a_log_without_freeze_records_saves_no_file_1134(tmp_path):
    assert _run_compose_up(tmp_path, "2026-12-29T04:17:05.1Z INFO: ready\n")[1] == []


def test_a_failed_save_does_not_stop_the_deploy_1134(tmp_path):
    result, saved = _run_compose_up(tmp_path, logs_fail=True)
    assert saved == [] and "not saved" in result.stderr


def test_only_the_newest_thirty_freeze_logs_are_kept_1134(tmp_path):
    _, saved = _run_compose_up(tmp_path, saved_before=32)
    names = [path.name for path in saved]
    assert len(names) == 30 and any("18384a1cbfd2" in name for name in names)
    assert "stall-recorder-abcdef1-02.log" not in names
    assert "stall-recorder-abcdef1-03.log" in names
