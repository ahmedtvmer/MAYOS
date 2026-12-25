# Factory Discord Bot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Discord bot that tells Thomas when master breaks and lets Thomas deploy a tested, server-only version to production with two taps.

**Architecture:** One small Python process on the server. Every 5 minutes it reads GitHub's public API and production's health page, a pure function decides what to say, and a thin Discord layer posts it. Deploys go through the file queue that already exists (#607); the bot never deploys anything itself.

**Tech Stack:** Python 3.12, discord.py 2.7, httpx 0.29, SQLite, Docker Compose, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-25-software-factory-design.md` (parts 1 and 4, build order step 1), ticket #591.

## Global Constraints

- New public repository `ahmedtvmer/mayos-factory`, default branch `master`. No secrets, server address, Discord id or Player data in it.
- Outgoing connections only. No FastAPI: step 1 has nothing to serve.
- Obeys only `FACTORY_OWNER_DISCORD_ID`. Anything from anyone else is ignored and logged without content.
- Runs as the server's `factory` user: no Docker socket, no sudo, no access to `/opt/mayos/data` or the API's secrets.
- Step 1 uses no GitHub token: MAYOS is public. Limit is 60 requests an hour, so at most 4 GitHub requests a poll (one poll each 5 minutes).
- Tests never contact Discord, GitHub or a server. They run in the repository's GitHub Actions, not on the PC.
- Every message is plain words. Commit ids are shown as 8 characters.

## Decisions this plan adds to the design

- **When the release needs the PC.** The design hides the button for app changes. The same applies to anything `deploy_server.sh pull` can't finish alone: `mobile/`, `web_landing/`, `data/` (library needs re-seeding), `deploy/`, `database/schema/`, `database/migration_manager.py` (automatic rollback is refused after a database change).
- **Player check.** It is part of the full suite on GitHub (`tests/test_player_check.py`), so a green `Unit, Concurrency & Telemetry Tests` covers it.
- **Alerts in step 1** are "master is broken" and "master is fixed". Server errors come in step 2. "Production is down" stays with UptimeRobot.
- **No Litestream yet.** Step 1's state can be rebuilt; losing it repeats one message. Backup moves to step 2, when the bot holds a queue and history. #591's backup criterion moves with it.

## Files (all in `mayos-factory`)

| File | Responsibility |
|---|---|
| `factory/config.py` | Read and check settings |
| `factory/github.py` | Read commits, checks and changed files |
| `factory/production.py` | Read production's version |
| `factory/rules.py` | Pure decisions: green, red, needs the PC |
| `factory/state.py` | SQLite: what was already said, the running deploy |
| `factory/deploy_queue.py` | Write a request, read a result |
| `factory/watch.py` | One poll: facts in, messages out |
| `factory/deploys.py` | Deploy, Confirm, result, timeout |
| `factory/messages.py` | All wording |
| `factory/bot.py`, `factory/__main__.py` | Discord connection only |
| `Dockerfile`, `compose.yaml`, `scripts/deploy.sh`, `README.md` | Running it |

## Review Focus

- A deploy result that never arrives: after 45 minutes Discord says so and the button works again. (Task 4)
- Confirm pressed late, when a newer version exists or tests turned red: refused with the reason, nothing written. (Task 4)
- Confirm pressed twice, or Deploy pressed during a deploy: exactly one request. (Task 4)
- GitHub or production not answering: no alert and no button; the next poll tries again. (Task 3)
- The bot restarts in the middle of a deploy: buttons still work and the result is still posted once. (Tasks 4 and 5)

---

### Task 1: Repository, settings and checks

**Files:** Create `pyproject.toml`, `factory/__init__.py`, `factory/config.py`, `tests/test_config.py`, `.github/workflows/ci.yml`, `scripts/check_public_repo.py` (copy from release-runner), `AGENTS.md`, `LICENSE`, `.gitignore`.

**Produces:** `Settings` (frozen dataclass) and `load_settings(env: Mapping[str, str]) -> Settings` with `discord_token: str` (hidden from `repr`), `owner_id: int`, `factory_channel_id: int`, `deploys_channel_id: int`, `queue_root: Path` (default `/queue`), `state_path: Path` (default `/data/factory.db`), `repo: str` (default `ahmedtvmer/MAYOS`), `health_url: str` (default `https://api.mayos.online/healthz`), `poll_seconds: int` (default 300, minimum 300).

- [ ] **Step 1: Write the failing tests**

```python
ENV = {"DISCORD_BOT_TOKEN": "t", "FACTORY_OWNER_DISCORD_ID": "1",
       "FACTORY_CHANNEL_ID": "2", "DEPLOYS_CHANNEL_ID": "3"}

def test_reads_settings_with_defaults():
    s = load_settings(ENV)
    assert (s.owner_id, s.poll_seconds, s.repo) == (1, 300, "ahmedtvmer/MAYOS")

@pytest.mark.parametrize("name", sorted(ENV))
def test_missing_setting_is_named(name):
    with pytest.raises(ConfigError, match=name):
        load_settings({k: v for k, v in ENV.items() if k != name})

def test_token_never_shows_in_repr():
    assert "secret-token" not in repr(load_settings({**ENV, "DISCORD_BOT_TOKEN": "secret-token"}))

def test_polling_faster_than_five_minutes_is_refused():
    with pytest.raises(ConfigError, match="FACTORY_POLL_SECONDS"):
        load_settings({**ENV, "FACTORY_POLL_SECONDS": "60"})
```

- [ ] **Step 2:** Push. Expected in CI: FAIL, `factory.config` missing.
- [ ] **Step 3:** Implement `factory/config.py`. CI runs `ruff check .`, `pytest -q`, `python scripts/check_public_repo.py` on pushes and pull requests to `master`, with `permissions: contents: read`.
- [ ] **Step 4:** Push. Expected: all three pass.
- [ ] **Step 5:** Commit `Settings and checks`.

### Task 2: Reading GitHub and production

**Files:** Create `factory/github.py`, `factory/production.py`, `tests/test_github.py`, `tests/test_production.py`, `tests/data/*.json` (recorded public answers).

**Produces:**
- `Commit(sha: str, title: str)`, `Check(id: int, name: str, status: str, conclusion: str | None)`, `Unavailable(Exception)`
- `GitHub(client: httpx.AsyncClient, repo: str)` with `async master_commits() -> list[Commit]` (newest first, first parents only, from one request of 50), `async checks(sha) -> list[Check]`, `async changed_files(base, head) -> list[str] | None` (`None` when there are 300 or more, because GitHub cuts the list there, or when `status` is not `ahead`)
- `async production_commit(client, url) -> str`: the leading 7 to 40 hex characters of `commit` (an image tag can carry a suffix)

- [ ] **Step 1: Write the failing tests** (with `httpx.MockTransport`)

```python
async def test_master_commits_follow_first_parents_only():
    # merge M (parents A, B); B is the branch commit and must not appear
    assert [c.sha for c in await gh.master_commits()] == [M, A]

async def test_three_hundred_files_is_unknown():
    assert await gh.changed_files(A, M) is None

async def test_files_are_unknown_when_master_is_not_ahead():
    assert await gh.changed_files(M, A) is None

@pytest.mark.parametrize("reply", [500, 403, "timeout", "not json"])
async def test_trouble_is_unavailable(reply):
    with pytest.raises(Unavailable):
        await gh.master_commits()

@pytest.mark.parametrize(("tag", "sha"), [("dcb7531a67d1", "dcb7531a67d1"), ("dcb7531a67d1-2", "dcb7531a67d1")])
async def test_production_commit_drops_the_suffix(tag, sha):
    assert await production_commit(client(tag), URL) == sha

async def test_unknown_production_commit_is_unavailable():
    with pytest.raises(Unavailable):
        await production_commit(client("unknown"), URL)
```

- [ ] **Step 2:** Push. Expected: FAIL, modules missing.
- [ ] **Step 3:** Implement. 15-second timeout, no retries (the next poll is the retry), no response text in exceptions.
- [ ] **Step 4:** Push. Expected: PASS.
- [ ] **Step 5:** Commit `Read master, checks and production's version`.

### Task 3: Decisions and one poll

**Files:** Create `factory/rules.py`, `factory/state.py`, `factory/messages.py`, `factory/watch.py`, `tests/test_rules.py`, `tests/test_watch.py`.

**Consumes:** Task 2's types.
**Produces:**
- `rules.verdict(checks: list[Check]) -> Verdict` where `Verdict(state: Literal["green", "red", "pending"], failed: tuple[str, ...])`. Newest check per name counts. Green needs every check finished as `success`, `skipped` or `neutral`, and these three present and `success`: `Lint`, `Unit, Concurrency & Telemetry Tests`, `Production Image Smoke Test`. Red is any `failure` or `timed_out`. Anything else, including `cancelled`, is pending.
- `rules.needs_pc(files: list[str] | None) -> str | None`: the reason in plain words, or `None`
- `State(path)` with `get(key) -> str | None`, `set(key, value)`, `clear(key)`
- `Message(channel: Literal["factory", "deploys"], text: str, deploy_sha: str | None = None)` in `messages.py`
- `Watch(github, health, state).poll() -> list[Message]` (async; `health` is an async callable returning production's commit)

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize(("path", "word"), [
    ("mobile/lib/main.dart", "app"), ("web_landing/index.html", "website"),
    ("data/food_prices.csv", "library"), ("deploy/deploy_server.sh", "deploy"),
    ("database/schema/definitions.py", "database"), ("database/migration_manager.py", "database")])
def test_release_needs_the_pc(path, word):
    assert word in needs_pc(["service/chat.py", path])

def test_server_only_release_does_not_need_the_pc():
    assert needs_pc(["service/chat.py", "tests/test_chat.py", "docs/DEPLOYMENT.md"]) is None

def test_unknown_files_need_the_pc():
    assert needs_pc(None)

def test_rerun_replaces_an_older_failure(): ...      # id 1 failure, id 2 success, same name -> green
def test_missing_required_check_is_pending(): ...
def test_cancelled_is_pending_not_red(): ...
def test_failed_names_are_listed(): ...              # verdict.failed == ("Lint",)

async def test_broken_master_is_said_once(): ...     # two polls, one "factory" message naming the failed check
async def test_fixed_master_is_said_after_broken(): ...
async def test_green_server_only_version_offers_deploy_once(): ...  # deploy_sha == full sha, text has "3 changes"
async def test_release_that_needs_the_pc_has_no_button(): ...       # deploy_sha is None, the reason is in the text
async def test_nothing_is_said_when_production_is_current(): ...
async def test_newest_pending_falls_back_to_the_green_one_before_it(): ...
async def test_trouble_says_nothing_and_recovers(): ...  # Unavailable -> []; next poll offers normally
async def test_a_poll_makes_at_most_four_github_requests(): ...
```

- [ ] **Step 2:** Push. Expected: FAIL.
- [ ] **Step 3:** Implement. `poll` walks from the newest commit until it reaches a green one or production's; final verdicts are stored so they are asked once, and at most two commits' checks are read a poll.
- [ ] **Step 4:** Push. Expected: PASS.
- [ ] **Step 5:** Commit `Decide what to say`.

### Task 4: Deploy, Confirm and the result

**Files:** Create `factory/deploy_queue.py`, `factory/deploys.py`, `tests/test_deploy_queue.py`, `tests/test_deploys.py`.

**Consumes:** `Watch`, `State`, `needs_pc`, `verdict`.
**Produces:**
- `DeployQueue(root: Path)` with `request(sha: str) -> str` (returns the request id) and `result(request_id: str) -> Result | None`; `Result(outcome: str, tail: str)`
- `Deploys(watch, queue, state, now: Callable[[], datetime])` with `async ask(sha) -> Reply`, `async confirm(sha) -> Reply`, `cancel(sha) -> Reply`, `async tick() -> list[Message]`; `Reply(text: str, buttons: Literal["none", "confirm"])`

The request file is exactly what `deploy/deploy_queue_runner.sh` reads: `requests/<id>.request`, two lines, id then the 40-character commit. Write it as `<id>.tmp`, mode 0644, then rename, so the runner never sees half a file.

- [ ] **Step 1: Write the failing tests**

```python
def test_request_file_is_what_the_runner_reads(tmp_path):
    rid = queue.request("a" * 40)
    assert (tmp_path / "requests" / f"{rid}.request").read_text() == f"{rid}\n{'a' * 40}\n"
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", rid)
    assert not list((tmp_path / "requests").glob("*.tmp"))

def test_short_or_strange_commit_is_refused(): ...     # ValueError, no file

@pytest.mark.parametrize(("outcome", "words"), [
    ("ready", "Done. Production runs"), ("rolled back", "went back to the version before"),
    ("refused: another deployment is running", "another deployment is running")])
async def test_result_is_posted_once(outcome, words): ...

async def test_ask_offers_confirm_with_the_short_id(): ...      # "Deploy aaaaaaaa to production?", buttons == "confirm"
async def test_confirm_writes_one_request(): ...
async def test_second_confirm_changes_nothing(): ...            # still one file, "already running"
async def test_confirm_after_ten_minutes_is_refused(): ...
async def test_confirm_is_refused_when_a_newer_version_is_ready(): ...
async def test_confirm_is_refused_when_checks_are_no_longer_green(): ...
async def test_confirm_is_refused_when_github_does_not_answer(): ...
async def test_no_result_after_45_minutes_is_said_and_unblocks(): ...
async def test_running_deploy_survives_a_restart(): ...         # new Deploys on the same state posts the result
```

- [ ] **Step 2:** Push. Expected: FAIL.
- [ ] **Step 3:** Implement. `confirm` reads GitHub and production again and applies the same rules; stored answers don't count. "ready" is said only after production's health page reports the new commit; otherwise the message says production still shows the old one. The output tail is never posted, only the outcome.
- [ ] **Step 4:** Push. Expected: PASS.
- [ ] **Step 5:** Commit `Deploy with a second tap`.

### Task 5: The Discord connection

**Files:** Create `factory/bot.py`, `factory/__main__.py`, `tests/test_bot.py`.

**Consumes:** everything above.
**Produces:** `FactoryBot(settings, watch, deploys)`, a `discord.Client` with `Intents.none()` plus guilds. Button ids are `deploy:<sha>`, `confirm:<sha>`, `cancel:<sha>`, handled in `on_interaction`, so they work after a restart.

- [ ] **Step 1: Write the failing tests** (fake interactions and channels)

```python
async def test_a_stranger_is_ignored_and_logged_without_content(): ...  # no response, no deploy call, log has no custom_id
async def test_owner_in_another_channel_is_ignored(): ...
async def test_each_button_reaches_its_action(): ...
async def test_unknown_or_broken_button_id_does_nothing(): ...
async def test_messages_never_ping(): ...              # AllowedMentions.none()
async def test_a_failing_poll_does_not_stop_the_loop(): ...
```

- [ ] **Step 2:** Push. Expected: FAIL.
- [ ] **Step 3:** Implement. Defer the interaction first (Discord waits 3 seconds). The poll runs every `poll_seconds`; `deploys.tick` runs every 15 seconds while a deploy is running.
- [ ] **Step 4:** Push. Expected: PASS.
- [ ] **Step 5:** Commit `Connect to Discord`.

### Task 6: Running it on the server

**Files:** Create `Dockerfile`, `compose.yaml`, `scripts/deploy.sh`, `README.md`, `tests/test_packaging.py`. In MAYOS: update `docs/DEPLOYMENT.md` (factory section).

- [ ] **Step 1: Write the failing tests**

```python
def test_container_is_locked_down():
    s = yaml.safe_load(Path("compose.yaml").read_text())["services"]["bot"]
    assert s["read_only"] is True and s["cap_drop"] == ["ALL"]
    assert s["security_opt"] == ["no-new-privileges:true"]
    assert "ports" not in s and "privileged" not in s
    assert s["restart"] == "unless-stopped" and s["mem_limit"] == "256m"
    assert not any("docker.sock" in str(v) or "/opt/mayos/data" in str(v) for v in s["volumes"])

def test_results_are_read_only():
    assert "/opt/mayos/deploy-queue/results:/queue/results:ro" in volumes
```

- [ ] **Step 2:** Push. Expected: FAIL.
- [ ] **Step 3:** Implement. Compose project `factory`; `user: "${FACTORY_UID}:${FACTORY_GID}"`; volumes are `/opt/factory/data:/data`, `/opt/mayos/deploy-queue/requests:/queue/requests` and the results line above; secrets from `/opt/factory/.env`. `scripts/deploy.sh` takes the host from `FACTORY_DEPLOY_HOST`, refuses a dirty tree or a commit that isn't on `origin/master`, copies the files to `/opt/factory/app` and starts the project.
- [ ] **Step 4:** Push. Expected: PASS, and CI builds the image.
- [ ] **Step 5:** Commit `Run the bot on the server`.
- [ ] **Step 6: Owner setup, with Thomas.** The README lists the exact commands: create the `factory` user, `/opt/factory` and its `.env` (mode 0600, typed on the server, never in chat), then the queue install from `docs/DEPLOYMENT.md` "Factory deploy queue". `/opt/mayos/src` already exists, so its clone step is skipped.
- [ ] **Step 7: Check for real.** (1) The bot posts in both channels. (2) A press from another Discord account does nothing. (3) A request file with a wrong commit comes back as "refused" and production's version is unchanged. (4) After `sudo reboot` is next needed anyway, or a container restart now, the bot returns by itself. (5) The first real Deploy happens only when Thomas taps it.

## Order and size

Tasks 1 to 6 run in order, each on its own pull request in `mayos-factory`, reviewed and merged there. Nothing in MAYOS changes except its documentation.
