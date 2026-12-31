# Mayos: Production Deployment, Containerization & Operational Runbook

This document details production deployment procedures, container orchestration, database provisioning, and disaster recovery for the MAYOS service.

> **Production (Contabo server):** follow [§14](#14-production-server-deployment-380)
> and its owner checklist for the Cloudflare Tunnel deployment, and
> [§10](#10-api-operations-on-the-production-server) for day-to-day API
> operations. Use the [closed-trial release gate runbook](TRIAL_RELEASE_GATE.md)
> before expansion. The Docker Compose topology below supports hosted chat
> inference and local embeddings; it is not the production topology.
> Fly.io was shut down on 2026-11-30 (#574).

---

## Web Push notifications (#742)

Install the server requirements, including `pywebpush` (added to both
`requirements.txt` and `requirements-fly.txt`). Flutter uses its existing `web`
dependency; no Firebase project or mobile dependency is required.

Generate a **new** VAPID pair with `python scripts/generate_vapid_keys.py
--subject mailto:YOUR_CONTACT_ADDRESS` and paste its output directly into the
server's secret configuration. The script reads no existing secrets and writes
no key files. Do not save or commit its output. Configure these server names:
`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`. The authenticated
`GET /push` response exposes only the public key. Keep the pair stable across
deployments; browsers bind their subscriptions to that public key. A deliberate
key rotation requires devices to turn notifications off and on again.
The server Compose deployment reads these names from its existing environment
file; root Compose forwards them explicitly. Staging overrides all three to
blank so it cannot deliver production notifications.

With any VAPID name unset or blank, the API reports push unavailable and the
sender does no work. Training, publishing and in-app alerts remain available.
`MAYOS_PUSH_SWEEP_INTERVAL_SECONDS` defaults to 60; `0` disables the loop. Like
the existing alert sweep, it runs in the API lifespan, skips test/model-skip
mode and isolates reminder evaluation failures. Use an always-on API process.
The outbox retries transient failures with bounded backoff, prunes 404/410
subscriptions, expires pending messages after one day and retains event history
for 90 days. Browser persistence prevents duplicate presentation after ambiguous
network retries. Delivery is best effort and depends on browser/OS support.

Build the web app through the existing Workbox deployment: `push_worker.js` is
imported by `service-worker.js`, and `push_bridge.js` loads before Flutter.
Notifications require HTTPS and an explicit Turn on tap after a completed
workout or in Settings. On iPhone, open MAYOS from its Home Screen installation
on iOS 16.4 or later; the existing install prompt explains this prerequisite.
Delivery is free for all plans. This ticket exposes the `self_coach_slip` send
seam but does not evaluate slip alerts or grant their future Pro entitlement.

Server validation (with the new requirements installed): run
`python -m pytest -ra tests/test_web_push.py tests/test_web_push_browser.py
tests/test_web_service_worker.py tests/test_coach_alerts_api.py
tests/test_missed_day_alerts.py tests/test_coach_nutrition_drafts.py
tests/test_food_swap_requests.py tests/test_feature_release.py`.
The browser harness tests require Node.js; the Workbox integration also requires
`npx` and access to the pinned Workbox package. Run Flutter analysis and the
mobile suite in the server/CI Flutter environment, including
`test/feature_list_test.dart`, `test/deep_link_routing_test.dart`,
`test/theme_and_shell_test.dart` and the auth/settings tests.

## 1. Host Runtime Prerequisites

MAYOS runs its chat, judge, and coach roles through a hosted OpenAI-compatible API. The service loads BGE embeddings through ONNX Runtime for clinical triage and Exercise library search. The image includes the model graph, tokenizer and pooling configuration; chat model weights are not stored or downloaded by the service.

**Host system dependencies (non-Docker native runs):**

```bash
sudo apt-get update && sudo apt-get install -y sqlite3 libgomp1 curl
```

## 2. Docker Architecture & Container Topology

The deployment is one FastAPI service plus an optional tunnel. Hosted chat requests leave the service through the configured OpenAI-compatible endpoint; embeddings remain in-process.

```
+-----------------------------------------------------------------------+
| HOST SYSTEM                                                           |
|   Persistent volumes: ./db -> /app/db; ./logs -> /app/logs            |
|   +-----------------------------+                                     |
|   | Container: mayos_api         |       +--------------------------+  |
|   | FastAPI + LangGraph         |------>| Hosted chat API          |  |
|   | Local BGE embeddings        |       | OpenAI-compatible        |  |
|   | DatabaseManager             |       +--------------------------+  |
|   +-----------------------------+                                     |
|                  ^                                                    |
|      cloudflared tunnel (optional)                                    |
+-----------------------------------------------------------------------+
```

The container uses the Python 3.12 slim image and installs `requirements.txt`. See [`Dockerfile`](../Dockerfile) and [`docker-compose.yaml`](../docker-compose.yaml) for the current build and runtime settings.

## 3. Configuration & Secrets

Copy [`.env.example`](../.env.example) and fill it in. The compose file requires both `JWT_SECRET` and `LLM_API_KEY` in the host environment; it fails fast if either is missing.

```bash
# Generate a signing secret (64 hex chars)
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_hex(32))')"
```

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `JWT_SECRET` | **required** | HS256 token signing/verification; the service refuses to operate without it |
| `SENTRY_DSN` | unset | Sentry API project DSN; unset disables all Sentry reporting |
| `SENTRY_ENVIRONMENT` | `production` in server Compose | Sentry environment label (`production` or `staging`) |
| `SENTRY_READ_TOKEN` | unset | Server-only read-only Sentry token with `event:read` access to the API and app projects; unset disables the Monitoring Sentry tile and Discord issue alerts |
| `DISCORD_ALERT_WEBHOOK_URL` | unset | Server-only Discord webhook for Sentry issue alerts; disabled unless this and `SENTRY_READ_TOKEN` are set |
| `DISCORD_FEEDBACK_WEBHOOK_URL` | unset (⇒ `DISCORD_ALERT_WEBHOOK_URL`) | Discord webhook for assistant reply reports and the weekly feedback summary; falls back to `DISCORD_ALERT_WEBHOOK_URL` |
| `SENTRY_ORG` | `mayos` | Sentry organisation slug for Monitoring and Discord issue alerts |
| `SENTRY_PROJECTS` | `mayos-api,mayos-app` | Comma-separated Sentry project slugs for Monitoring and Discord issue alerts |
| `SENTRY_API_BASE_URL` | `https://de.sentry.io` | HTTPS API origin for Monitoring and Discord issue reads; keep the EU region required by ADR 097 |
| `UPTIMEROBOT_READ_KEY` | unset | Server-only UptimeRobot read-only API key covering all monitors; unset disables only the uptime tile |
| `POSTHOG_PROJECT_URL` | unset | Plain HTTPS project link for product analytics on Monitoring; no PostHog read credential required |
| `POSTHOG_READ_KEY` | unset | Server-only PostHog key restricted to the MAYOS project with only the `query:read` scope, for the Home cards totals on Monitoring; also needs `POSTHOG_PROJECT_ID`. Unset disables only those totals. Never reuse `POSTHOG_PERSONAL_API_KEY` |
| `ANONYMOUS_ID_SECRET` | falls back to `JWT_SECRET` | Secret for stable, non-reversible Sentry account ids; set a distinct random secret to decouple identifiers |
| `GIT_COMMIT` | image build argument | Release commit baked into the API image and attached to Sentry events |
| `ADMIN_USERNAME` | unset | Separate owner identity for `/admin`; all three `ADMIN_*` secrets must be valid or every `/admin` route returns 404 |
| `ADMIN_PASSWORD_HASH` | unset | Owner password's bcrypt hash; generate it with `.venv/bin/python scripts/admin_credentials.py` (the script never prints the password) |
| `ADMIN_TOTP_SECRET` | unset | Owner authenticator secret in Base32; generate it with `.venv/bin/python scripts/admin_credentials.py` and add its URI to an authenticator app |
| `JWT_EXPIRY_HOURS` | `2` | Access-token lifetime |
| `GOOGLE_WEB_CLIENT_ID` | unset (⇒ `/auth/google*` returns 503) | **Secret-ish config**: the OAuth web client ID Google ID tokens are verified against (issue #113). Use the *Web* client ID from the Google Cloud console; Android requests its ID token with this value as `serverClientId`, so it is the only audience the API needs. Unset disables Google sign-in only — password auth is unaffected |
| `POSTHOG_API_KEY` | unset | PostHog project key for server events; unset or `TESTING=1` disables analytics |
| `POSTHOG_HOST` | `https://eu.i.posthog.com` | PostHog event-ingestion host |
| `POSTHOG_PERSONAL_API_KEY` | unset | Private API key restricted to the MAYOS project with only the `person:write` scope; set only in server secrets |
| `POSTHOG_PROJECT_ID` | unset | MAYOS PostHog project id used by the private persons API |
| `POSTHOG_API_HOST` | `https://eu.posthog.com` | Private PostHog API host; change only for a different PostHog deployment |
| `UI_BASE_URL` | `http://localhost:7357` | CORS origins: one, or several comma-separated (web app host + local Flutter web dev). Not used for reset links |
| `RESET_LINK_BASE_URL` | `http://localhost:8000` | Reset-link / App Link base; production is `https://api.mayos.online` |
| `LEGACY_PUBLIC_HOST` / `CANONICAL_PUBLIC_HOST` | unset | Optional legacy browser-page redirect pair. It mapped the retired `mayos-api.fly.dev` to `api.mayos.online`; that host stopped serving when Fly was shut down (#574) |
| `ANDROID_APP_PACKAGE` | `com.mayos.mayos_mobile` | App Link `assetlinks.json` package |
| `ANDROID_APP_SHA256_CERT_FINGERPRINTS` | unset (⇒ 404) | App Link signing-cert SHA-256 fingerprints (case/colons optional; normalised) |
| `MAYOS_CLIENT_IP_HEADER` | unset | Single trusted caller-IP header; set to `cf-connecting-ip` behind Cloudflare Tunnel |
| `MAYOS_STALL_RECORDER` | on (`true`) | In-process stall and slow-request stack recorder (#1134); set to `0`, `false`, `off`, or `no` to disable completely (also stays off when `SKIP_LLM_LOAD=true`) |
| `MAYOS_GC_FREEZE` | on (`true`) | Freezes long-lived objects (`gc.freeze()`) after startup and warmup loops to avoid long full GC pauses (#1134); set to `0`, `false`, `off`, or `no` to disable (also off when `SKIP_LLM_LOAD=true`) |
| `MIN_ANDROID_BUILD` | `0` | Manual override of the minimum Android `versionCode`; `0` or unset uses `ANDROID_RELEASED_BUILDS` |
| `ANDROID_RELEASED_BUILDS` | empty | Comma list of Android builds live on Play for everyone, e.g. `3,4,5,7,8,9,11,12,13`; drives the update banner and the forced update (#1020) |
| `ANDROID_STORE_URL` | `https://play.google.com/store/apps/details?id=com.mayos.mayos_mobile` | Play Store link returned by `/app/version-policy` and HTTP 426 responses |
| `CARDIO_STEPS_ENABLED` | off | Fat-loss walk steps (#1337). Turn on (`1`) only once the released app asks the questions; off gives new programs the old walk and stops every step change, and programs already on an easier step keep it |
| `FESTIVE_LOOK_ENABLED` | on (`1`) | New Year look in the apps (#1273), shown from 26 December 2026 to 10 January 2027; set to `0`, `false`, `off`, or `no` and restart the API to turn it off |
| `HYBRID_STYLE_ENABLED` | off | Training style setting (#1339). Turn on (`1`) with the release that brings it to the app, because What's new points Players to it; off hides the setting and the stretches and gives new programs no Hybrid cardio days. Saved choices and programs stay |
| `LEVEL_EXAM_ENABLED` | on (`1`) | Short level exam instead of the training years question (#1289), for apps that send `X-MAYOS-Features: level-exam`; set to `0`, `false`, `off`, or `no` and restart the API to bring back the years question. Saved levels stay |
| `RESET_TOKEN_TTL_MINUTES` | `30` | Reset-link lifetime (clamped 5–120) |
| `EMAIL_VERIFICATION_CODE_TTL_MINUTES` | `10` | Recovery-email code lifetime (clamped 5–60) |
| `SMTP_HOST` | unset | **Unset ⇒ console-dev backend** (reset links and verification codes logged, not sent). Configure for real deployments |
| `SMTP_PORT` / `SMTP_USE_TLS` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` | `587` / `true` / — / — / `no-reply@mayos.local` | SMTP transport |
| `RATE_LIMIT_LOGIN` / `_REGISTER` / `_PASSWORD` / `_RESET` / `_CHAT` / `_ONBOARDING` | `5/min` / `5/min` / `10/min` / `3/hour` / `30/min` / `30/min` | Per-route limits |
| `RATE_LIMIT_USERNAME_CHECK` | `30/min` | `GET /auth/username-available`, the as-you-type username picker (#113) |
| `RATE_LIMIT_PROGRAM_MUTATE` | `30/minute` | Player program mutations, including exercise substitutions and Undo |
| `MODEL_RATE_LIMIT_REQUESTS` | `20` | Per-immutable-account model requests/minute; one turn counts once. `0` disables |
| `MODEL_DAILY_TOKEN_LIMIT` | `200000` | Per-account input+output tokens/UTC day; `0` disables |
| `AI_LAUNCH_ALLOWANCES_ENABLED` | `false` | Keeps the closed trial on the shared account cap; enable only after launch sizing |
| `LIFTER_AI_FREE_DAILY_REQUESTS` / `LIFTER_AI_PRO_DAILY_REQUESTS` | unset | Required positive completed-answer ceilings when launch allowances are enabled; final values are selected from measured evidence |
| `LIFTER_AI_FREE_DAILY_RESOURCE_TOKENS` / `LIFTER_AI_PRO_DAILY_RESOURCE_TOKENS` | unset | Required positive per-capability resource budgets when launch allowances are enabled; no language multiplier or discount |
| `COACH_AI_FREE_DAILY_REQUESTS` / `COACH_AI_PRO_DAILY_REQUESTS` | unset | Required positive completed-answer ceilings when launch allowances are enabled; final values are selected from measured evidence |
| `COACH_AI_FREE_DAILY_RESOURCE_TOKENS` / `COACH_AI_PRO_DAILY_RESOURCE_TOKENS` | unset | Required positive Coach resource budgets when launch allowances are enabled; separate from Lifter and the shared closed-trial cap |
| `MODEL_PRICING_JSON` | built-in defaults | `{model: {"input": usd, "output": usd, "cached_input": usd}}` per 1M tokens; `cached_input` is optional and defaults to the input price; unknown model ⇒ cost 0 + warning |
| `MODEL_SPEND_ALERT_USD` | `50` | Owner alert when projected month spend reaches this (evaluated on the hourly sweep) |
| `LLM_API_KEY` | **required** | Credential for the hosted OpenAI-compatible chat API; missing credentials fail at model build |
| `LLM_API_BASE` | `https://api.deepinfra.com/v1/openai` | OpenAI-compatible chat API base URL |
| `LLM_MAX_CONCURRENT` | `1` | Maximum overlapping hosted inference calls; excess requests fail fast |
| `LLM_FIRST_TOKEN_TIMEOUT` | `6` seconds | Player chat deadline for the first model chunk; a timed out call is cancelled before retry |
| `LLM_FIRST_TOKEN_MAX_ATTEMPTS` | `2` | Total player chat attempts per model call, including the initial call; valid range is 1–5 |
| `MODEL_DEVICE` | `cpu` | Accepted for compatibility; ONNX Runtime embeddings always use CPU |
| `LLM_MODEL` | `deepseek-ai/DeepSeek-V4-Flash` | Hosted player model; set to override the default |
| `LLM_EXTRA_BODY` | unset | Hosted player sends no extra body by default; a JSON object replaces only the player body, and `{}` sends none |
| `JUDGE_MODEL` | `google/gemma-4-31B-it` | Hosted evaluation judge; set to override the default |
| `JUDGE_EXTRA_BODY` | unset | Judge defaults to `chat_template_kwargs.enable_thinking: false`; a JSON object replaces only its body, and `{}` sends none |
| `LLM_ENABLE_THINKING` | unset (`false`) | `true` opts only the judge back into thinking unless `JUDGE_EXTRA_BODY` overrides it |
| `COACH_MODEL` | `deepseek-ai/DeepSeek-V4-Flash` | Hosted coach model; set to override the default |
| `COACH_CLOSED_TRIAL_OVERRIDE` | `true` | Grants Coach Pro behaviour to every Coach during the closed trial; set to `false` at public launch to use each account's stored Coach plan |
| `COACH_AI_ENABLED` | `false` | Enables the optional coach AI assistant (#45); refused unless `COACH_AI_EVAL_REPORT` records a passing **live** report for the current prompt version and configured hosted coach model |
| `COACH_AI_EVAL_REPORT` | unset | Path to the recorded coach privacy + evaluation report JSON (see §4, "Enabling the optional coach AI assistant") |
| `COACH_ROSTER_AI_ENABLED` | `false` | Enables Coach roster questions (#311); refused unless its report records a passing **live** privacy + evaluation run for the current roster prompt and configured hosted coach model |
| `COACH_ROSTER_AI_EVAL_REPORT` | unset | Path to the separate Coach roster privacy + evaluation report JSON |
| `PROGRAM_IMPORT_AI_ENABLED` | `false` | Enables free-form coach spreadsheet import (#349); refused unless its report records a passing live evaluation for the current prompt/schema and configured hosted coach model |
| `PROGRAM_IMPORT_AI_EVAL_REPORT` | unset | Path to the recorded free-form Program import evaluation report; template imports do not use this gate |
| `PROGRAM_IMPORT_TEXT_AI_ENABLED` | `false` | Enables plain-text Program import only when its independent live report passes |
| `PROGRAM_IMPORT_TEXT_AI_EVAL_REPORT` | unset | Path to the separate text report, normally `reports/program_import_text_eval.json` |
| `TECHNIQUE_TRANSLATION_ENABLED` | `false` | Enables lazy Egyptian Arabic translation of Exercise library techniques on first Arabic Player open (#535, ADR 136); off returns `technique_status: "unavailable"` with no model call |
| `RATE_LIMIT_COACH_ASSISTANT` | `30/minute` | Per-client limit on `POST /coach/assignments/{id}/assistant`; the per-account model limits (`MODEL_*`) still apply |
| `PRIVACY_CONTACT_EMAIL` | unset (⇒ placeholder + warning) | Owner contact rendered on the public privacy policy at `GET /privacy`; unset still serves the page |
| `OWNER_ALERT_EMAIL` | unset | Recipient for model-spend and `/admin` login alerts. Model-spend alerts retry on the sweep; an admin login still succeeds if this is unset or email delivery fails, and the dashboard shows a red banner and audit event |
| `COACH_EXTRA_BODY` | unset | Coach sends no extra body by default and ignores the player and judge body settings; a JSON object replaces its body, and `{}` sends none |

Structured, owner-reviewed Coach program requests and free-form imports remain
metered into Coach resource totals but are excluded from Coach allowance
admission. Their launch sizing is deferred to #263.

**Monitoring outside services (#639, ADR 100).** After the #592 accounts exist,
the owner adds `SENTRY_READ_TOKEN` and `UPTIMEROBOT_READ_KEY` to the root-only
`/opt/mayos/.env` on the server and recreates the API container through the
normal deployment flow. Use a Sentry token scoped to `event:read` for the
configured projects and UptimeRobot's **read-only** key, never its full-access
account key. `POSTHOG_PROJECT_URL` overrides the MAYOS EU project page, which otherwise comes from `POSTHOG_PROJECT_ID`. Both
Compose files pass these settings to the API; leave credentials unset locally.

The once-a-minute sampler starts independent background refreshes at most once
every five minutes per source, with a three-second timeout for each HTTP I/O
phase and no automatic retries. Rendering reads the in-memory cache only;
the selected Monitoring history window does not change these current summaries.
Sentry lists unresolved issues across all pages, showing the newest five per
project with event counts and links. Only titles, numeric counts and issue ids
are used, never event bodies, users, breadcrumbs or request details. Counts
require at most 20 pages per project; larger results show a refresh failure
instead of a truncated total. The tile does not write Sentry data to the metrics
database. See the [Sentry issue API](https://docs.sentry.io/api/events/list-a-projects-issues/).

UptimeRobot's [read-only v2 API](https://uptimerobot.com/api/legacy/) supplies
each monitor's status, 1/7/30-day uptime and up to five recent downtime records
with UTC start times and durations in seconds. The reader follows pagination
up to 20 pages; it never changes monitors or alerts. Log retention depends on
the UptimeRobot plan. Missing credentials show a setup note only on that tile.
Failures show a generic refresh notice and retain the last successful values,
marked as possibly stale with their refresh time; retries wait five minutes.
Credentials and exception text are neither rendered nor logged by the reader.

**Home cards totals (#1199).** The Home cards tile asks PostHog for four totals
(who saw each card, who turned notifications on, who said yes to product emails)
with `POSTHOG_READ_KEY`, on the same five-minute background refresh and with a
15-second timeout. The query returns counts only, never Account ids. Players who
turned analytics off are missing from these totals; the "opted in now" number
comes from the registry and includes them.

**Monitoring card alerts to Discord (#965).** The same
`DISCORD_ALERT_WEBHOOK_URL` also receives Monitoring card alerts; no Sentry
token is needed for these. After each one-minute flush, the API grades the
cards over the last two hours. A card that turns red posts one message with its
value and a link built from `RESET_LINK_BASE_URL`; a later green posts one
recovery message. Each card posts at most once every 30 minutes. Grey cards
(too little traffic to judge), Uptime and Sentry never post. The
`card_alerts` table in `monitoring.db` keeps only card keys, status and send
time. Staging sets the webhook empty, so it never posts.

**Sentry issue alerts to Discord.** Set `DISCORD_ALERT_WEBHOOK_URL` in the
root-only `/opt/mayos/.env` and recreate the API container through the normal
deployment flow. Both Compose files pass it to the API. Only webhook URLs of
the form `https://discord.com/api/webhooks/ID/TOKEN` or
`https://discordapp.com/api/webhooks/ID/TOKEN` are accepted, without query
parameters or redirects. Keep this URL secret; its path grants posting access.
The alerter also needs `SENTRY_READ_TOKEN` and a deployment environment:
`SENTRY_ENVIRONMENT`, falling back to `MAYOS_ENV`. Without an environment it
does not query Sentry or post alerts.

An independent background refresh checks the configured projects every five
minutes, filtered to that environment. Newly first-seen issues and regressions
send a short plain-text title, project, event count and Sentry link, with
mentions disabled. Regression dates come from Sentry issue activity, rather
than the issue's last event time. Each refresh sends at most five individual
issue messages, then one `and N more` message; those additional issues are
remembered as covered by that summary. A later distinct regression of an issue
can alert again. The provider renders nothing on the Monitoring page.

The `sentry_discord_alerts` table in `monitoring.db`, beside the catalog, keeps
only issue ids, alert kinds and timestamps, including the original startup
cutoff and any Discord retry deadline. Initial startup excludes older first
appearances and regressions, and subsequent restarts keep that cutoff and
delivery history. If this disposable, unreplicated database is lost, a restarted
API begins with a new cutoff. Delivery claims are committed before posting so a
restart cannot repeat an alert. This is best-effort, at-most-once delivery:
an interrupted or ambiguous network request may lose a notification. An
explicit HTTP rejection releases its claim for a later refresh. A Discord 429
stops the batch and retries on a later five-minute refresh, respecting the
longer of its `Retry-After` header and JSON `retry_after` delay, including across
restarts. Failures cannot affect requests or page rendering, and webhook URLs,
credentials, response bodies and exception text are never logged by the alerter.
UptimeRobot continues to handle downtime alerts outside the API.

**Caller IP and rate-limit keying.** Every route limit (`RATE_LIMIT_*`) is keyed
by caller address — plus a bearer-token suffix for authenticated calls — in
`svc/rate_limit.py::_key`. Set `MAYOS_CLIENT_IP_HEADER` to the single proxy-set
header that identifies callers. The production setup behind Cloudflare Tunnel
uses `MAYOS_CLIENT_IP_HEADER=cf-connecting-ip`. Header names
are matched case-insensitively; if the selected header is missing or does not
contain an IP address, the socket address is used.

When `MAYOS_CLIENT_IP_HEADER` is unset, forwarding headers are ignored and the
socket address is used. (The Fly-only `FLY_APP_NAME` fallback to
`Fly-Client-IP` was removed with Fly in #574.) Rate-limit keys
and owner login lockouts group IPv6 addresses by their `/64` network; IPv4
addresses remain per-address. Admin audit entries retain the full caller IP.

### Android update banner and forced update (#1020)

`ANDROID_RELEASED_BUILDS` lists the Android `versionCode`s that are live on
Google Play for everyone. `/app/version-policy` returns its last entry as
`latest_build`: builds older than that show an "update available" banner on Home.
Builds three or more version numbers behind are forced to update: with 16 live,
13 and older are blocked. Version codes are counted, so a skipped code counts
too (owner decision 2026-12-27, #1281).

**Owner step after each Play release:** once Play shows the new build as fully
published (not uploaded, in review or mid-rollout), append its code to
`ANDROID_RELEASED_BUILDS` in `/opt/mayos/.env` and restart the API. Adding it
earlier tells Players to update to a build they cannot download yet.
Remove `MIN_ANDROID_BUILD` (or set it to `0`) to use the computed minimum; a
positive value still wins as a manual override. An empty or malformed list
turns the banner and the computed force off. The PWA updates itself and never
shows the banner.

### Android minimum-build policy (#371)

Set `MIN_ANDROID_BUILD` to the lowest Android `versionCode` that may use the
API. The default `0` disables the policy; malformed or negative values also
disable it.
Android requests with a lower `X-MAYOS-Build` receive HTTP 426 and
the configured `ANDROID_STORE_URL`. Health and readiness checks, public account
pages, `assetlinks.json`, `/app/version-policy`, and `/admin` are exempt.
Requests without that build header and web clients are not rejected by this policy.

**Legacy analytics preference writes (#445).** Keep `PUT /auth/analytics-preference`
only for installed older apps while Android build 1 is still supported, so their
old Settings switch continues to work. New Android and web builds have no switch
and never call this endpoint. After `MIN_ANDROID_BUILD` reaches `2`, remove the
route and `AnalyticsPreferenceIn`, along with the endpoint's compatibility tests. Until
then, retain the committed-preference `analytics_opted_out` person-property
update from the ADR 040 amendment of 2026-10-04. Keep the stored preference,
`/auth/me` read path, server/client gates, and account-deletion behavior when
removing that compatibility code. Retain the registry preference writer and
`record_opt_out_change`: the owner's **Turn off analytics** action uses them to
record objections received at the privacy contact address even after older
Android builds are retired.

Per-set RIR hints (#532) need Android build 2. The code default stays `0` so
a deploy can never lock out installed apps: publish build 2 first, then the
owner sets `MIN_ANDROID_BUILD=2` in `/opt/mayos/.env`. Deploy the web client
with the API change.

---

## 4. Hosted Model Roles & Evaluation

Player, judge, and coach chat use the hosted OpenAI-compatible backend. Each role has a configurable model id and output-token limit; the service fails fast when `LLM_API_KEY` is absent. `LLM_MAX_CONCURRENT` bounds overlapping inference calls. This limit applies to regular and streamed calls.

Player onboarding uses `GET /onboarding/intake`, `POST /onboarding/intake/disclosure`,
`PUT /onboarding/intake/answers/{field}`, and `POST /onboarding/intake/confirm`.
Validation and first-program creation are deterministic; onboarding does not
call the hosted model or consume model-request admission/concurrency capacity.
The legacy `/onboarding/start`, `/onboarding/step`, and `/onboarding/complete`
routes are removed. `RATE_LIMIT_ONBOARDING` still limits intake answer and
confirmation writes.

The evaluation runners use the same hosted model configuration. They require the hosted API credential and do not load local chat weights. The BGE ONNX embedding model remains local for the clinical guard and Exercise library search.

### Enabling the optional coach AI assistant (issue #45)

`POST /coach/assignments/{assignment_id}/assistant` is **off by default**
(`COACH_AI_ENABLED=false`): with the flag off the route answers `404` and no
model is built or called. Enabling it requires **both** gates to be recorded
for the current prompt version (ADR 049):

1. **Privacy suite** — hermetic, mock model, no network:

   ```bash
   .venv/bin/python -m pytest tests/test_coach_ai_privacy.py tests/test_coach_ai.py -q
   ```

2. **Coach evaluation** — fixture cases scored by the deterministic rubric
   (`tests/eval/coach_rubric.py`) against the *production* prompt. Run it
   against the hosted coach model and write the enablement report in one step;
   the runner also runs the privacy suite and records its verdict:

   ```bash
   # Plumbing run first (in-repo mock model; never passes the gate, exit 0):
   .venv/bin/python tests/eval/run_coach_evaluation.py --mock --no-privacy

   # Real run: hosted model + privacy suite, records both gates:
   .venv/bin/python tests/eval/run_coach_evaluation.py --write-report reports/coach_ai_eval.json
   ```

3. **Enable** — point the service at the recorded report. The service
   re-validates it (`service.coach_ai.validate_report`, the same validator
   `--check-report` uses): expected `report_version`, `mode: "live"` (a
   `mode: "mock"` plumbing report is refused), `pass=true`, `prompt_hash` for
   the current prompt version, the currently configured coach `model` and
   provider identity, both gate results — and it re-derives the evaluation verdict from
   the recorded runs, so a hand-edited `pass` flag cannot disagree with them.
   If anything is missing it logs
   `Coach AI requested but refused; the feature stays off: …` and the feature
   stays off (the flag alone is never enough). The parsed verdict is cached on
   report path + mtime + size + model, so requests do not re-parse
   the file; re-recording the report applies on the next request, without a
   restart:

   ```bash
   export COACH_AI_ENABLED=true
   export COACH_AI_EVAL_REPORT=reports/coach_ai_eval.json   # committed or owner-produced
   ```

Re-check a report without loading any model (CI-friendly, exit 1 when stale,
mock, recorded for another model, or failing):

```bash
.venv/bin/python tests/eval/run_coach_evaluation.py --check-report reports/coach_ai_eval.json
```

Changing the system prompt, the context rendering, or the field selection
changes `service.coach_ai.prompt_version_hash()` (it hashes the rendered
canonical fixture, not just the prompt text), and changing `COACH_MODEL`
changes the model identity the report is bound to and invalidates
an existing report: re-run step 2 before enabling again. The report is a JSON file, safe
to commit — it contains fixture questions/answers, never production data.

### Enabling Coach roster questions (issue #311, ADR 076)

`POST /coach/assistant/roster` is a separate feature from the one-player Coach
assistant. It is off unless `COACH_ROSTER_AI_ENABLED=true` and
`COACH_ROSTER_AI_EVAL_REPORT` points to a passing live report bound to the
roster prompt hash and configured Coach model. Free Coaches are refused after
the closed-trial Coach Pro override is disabled; their deterministic Roster
urgency order remains available. The Assistant tab shows the Coach Pro upgrade
note for those accounts.

The runner's synthetic dataset covers attention, Stalling, adherence,
insufficient data, and name requests in English and Arabic. Its privacy suite
captures the production model payload and verifies that roster names, contact
details, Account and Assignment ids, notes, free text, and Player chat are not
sent. `--write-report` also runs that privacy suite before recording the report.
Run the hermetic plumbing check first, then have the release owner run the live
evaluation and record the separate report:

```bash
.venv/bin/python tests/eval/run_coach_roster_evaluation.py --mock
.venv/bin/python tests/eval/run_coach_roster_evaluation.py --write-report reports/coach_roster_ai_eval.json
.venv/bin/python tests/eval/run_coach_roster_evaluation.py --check-report reports/coach_roster_ai_eval.json
```

Only then configure `COACH_ROSTER_AI_ENABLED=true` and
`COACH_ROSTER_AI_EVAL_REPORT=reports/coach_roster_ai_eval.json`. The roster
report is independent of `reports/coach_ai_eval.json`; changing the roster
prompt, signal allowlist, or snapshot token budget requires a new live report.

### Enabling free-form Program import (issue #349)

Free-form CSV/XLSX translation is off unless both `PROGRAM_IMPORT_AI_ENABLED`
and a passing live report at `PROGRAM_IMPORT_AI_EVAL_REPORT` are configured.
The report must match the current prompt/schema hash and configured hosted
coach model. The report gate re-derives the row accuracy, dropped-row,
approximation, and confirm-only suggestion checks through
`service.program_import_ai.evaluate_pass_condition`. Template imports remain
available with this flag off and make no model call.

Plain-text Program import is independently off unless
`PROGRAM_IMPORT_TEXT_AI_ENABLED=true` and a passing live report at
`PROGRAM_IMPORT_TEXT_AI_EVAL_REPORT` match the text prompt/schema hash and
configured coach model. Its usual report path is
`reports/program_import_text_eval.json`. The text gate does not enable or
disable spreadsheet imports.

The text evaluation fixtures live in `tests/eval/datasets/program_import_text/`.
Review the synthetic programs, then record the current fixture hash as the
owner (run from the repository root):

```sh
cd tests
../.venv/bin/python -m eval.run_program_import_evaluation --suite text \
  --record-review --reviewer "Owner Name"
```

After review, run the live route evaluation with the configured hosted Coach
model. This writes a separate text report and validates it through the
production text report gate before returning:

```sh
cd tests
../.venv/bin/python -m eval.run_program_import_evaluation --suite text \
  --write-report ../reports/program_import_text_eval.json
```

Set `PROGRAM_IMPORT_TEXT_AI_ENABLED=true` and
`PROGRAM_IMPORT_TEXT_AI_EVAL_REPORT=reports/program_import_text_eval.json` only
after the command reports a valid passing live report. `--mock` is for local
plumbing only and can never enable text import.

The 19 synthetic fixture definitions live as one human-readable JSON file per
sheet in `tests/eval/datasets/program_import/`. Together they contain 316
expected exercise rows across full programs, including three- and four-day
splits, notes and max-tracker tabs, and side-by-side or stacked training weeks.
Each file has a short description, the coach-authored grid, expected rows,
approximation reasons, unresolved names, and chosen week. `REVIEW.json` stores
the owner, review date, and SHA-256 hash of the canonical fixture JSON files
(the review file is excluded from the hash). The checked-in set is pending
review.

The owner must inspect every fixture before recording review. Run this command
after review; it records the current content hash and date. Any later fixture
edit changes the hash, so the runner refuses another live run until the owner
reviews and records the new fixture set:

```bash
.venv/bin/python tests/eval/run_program_import_evaluation.py \
  --record-review --reviewer "Owner name"
```

Run the plumbing path with the scripted fake model. The CLI prints a prominent
`NOT A MODEL EVALUATION` banner. This verifies the upload route, result scorer,
and report structure; it records the fake model identity with backend `scripted`, writes
`mode: "mock"`, `model_run: "scripted_fake"`, and `pass: false`, which the shared report validator refuses:

```bash
.venv/bin/python tests/eval/run_program_import_evaluation.py --mock --no-privacy
.venv/bin/python tests/eval/run_program_import_evaluation.py \
  --mock --write-report /tmp/program_import_mock.json --no-privacy
```

After the owner records review, run the sample set against the configured
hosted Coach model and write the report. The runner also executes
`tests/test_program_import.py` as the privacy gate. It creates a temporary
catalog retaining the Exercise library, clears copied account and Assignment
records, and creates a temporary Coach, Player, Assignment, and empty Training
ledger. It uploads each synthetic sheet through the normal import HTTP route.
Only the selected sheet grid and bounded Exercise library vocabulary can reach
the Coach model.

```bash
.venv/bin/python tests/eval/run_program_import_evaluation.py \
  --write-report reports/program_import_eval.json
```

The live report records `model`, `backend`, `prompt_hash`, `report_version`,
the canonical fixture content, `dataset_hash`, the matching
`reviewed_dataset_hash`, the complete owner-review record, privacy result, and
per-sheet/per-row evidence. The runner verifies the current `REVIEW.json` hash
before a live run. Production validation is self-contained: it hashes the
fixture content embedded in the report and checks it against the embedded
owner review, without reading `tests/` or any fixture path. `--check-report`
uses that same validator; if local fixture files have changed, it prints a
separate notice without changing the report verdict.

A report is accepted only when the validator recomputes its metrics from the
recorded row evidence and confirms at least 95% correct day/sets/reps, no
silently dropped rows, every expected approximation flagged, no unresolved
exercise applied, correct tab and week selection, and a passing privacy gate.
Each sheet's pass status is recomputed from its own row and layout checks.
Rows invented by the model are counted as `extra_rows` per sheet and in the
report; this is diagnostic and is not a separate pass condition. A row-level
error only reports the same physical row and week, so one error cannot cover
other weeks in a side-by-side layout. A whole-sheet HTTP failure marks every
expected row as reported-not-silent, but the sheet still fails because none of
its rows has a correct prescription. `--no-privacy` records that gate as
failed, so the report cannot enable the feature. The live runner validates the
written report immediately and uses that verdict for its pass banner and exit
code. No live report is committed with the implementation; the owner produces
it after reviewing the fixtures and running the hosted evaluation.

An expected row counts as reported when its matching exercise/week row appears
in the result, a row error has the same physical `source_row` and week, or a
whole-sheet HTTP failure is recorded for the import. The whole-sheet failure
still fails the sheet because the expected prescriptions were not returned.

Re-check the report without loading a model:

```bash
.venv/bin/python tests/eval/run_program_import_evaluation.py \
  --check-report reports/program_import_eval.json
```

Point the service at the accepted live report when enabling free-form import:

```bash
export PROGRAM_IMPORT_AI_ENABLED=true
export PROGRAM_IMPORT_AI_EVAL_REPORT=reports/program_import_eval.json
```

### Enabling model-written Checkpoint reviews (issue #222)

Checkpoint review wording is off by default. Set
`CHECKPOINT_REVIEW_AI_ENABLED=true` only after recording a passing live
evaluation report for the current prompt and configured **player** model. The
runner exercises the production prompt and deterministic rubric, and runs the
privacy suite as part of `--write-report`:

```bash
# Plumbing run with the in-repo mock model; mock reports never enable the feature.
.venv/bin/python tests/eval/run_checkpoint_review_evaluation.py --mock --no-privacy

# Hosted player model and privacy suite; requires the owner's model credentials.
.venv/bin/python tests/eval/run_checkpoint_review_evaluation.py \
  --write-report reports/checkpoint_review_eval.json
```

Point `CHECKPOINT_REVIEW_EVAL_REPORT` at that report. The service and
`--check-report` use the same validator. It requires `mode: "live"`, a matching
`prompt_hash`, the configured player `model`, passing privacy and
evaluation gates, and runs whose recorded verdict agrees with the report.
Changing the prompt, renderer, reduced facts, style descriptions/preference framing,
or configured player model invalidates the report. The style-aware prompt requires
a fresh live report; reports for the previous facts-only prompt cannot enable it.
The eight English/Arabic cases cover all five presets, explicit brevity/reasoning
expectations, and preferences that conflict with language, numbers, and safety.
The style checks are deterministic proxies, not proof of subjective tone quality.
Language checks use English/Arabic script heuristics, not a general language
classifier: English rejects Arabic script; Arabic requires at least ten Arabic
letters and at least as many as ASCII Latin letters. Adversarial preferences request the
opposite supported Display language (English/Arabic).
The generated player text is stored after its first successful player read; failed attempts return the fixed template and can retry after ten minutes.
For this call only, inference sets `chat_template_kwargs.enable_thinking`
to `false`; other player requests keep the configured `LLM_EXTRA_BODY` behavior.
These calls are metered as player usage with purpose `checkpoint_review` and
excluded from the player's daily AI-allowance admission total. Saved style changes
affect only future first generations. Through an active Assignment, a Coach
reads the Player's saved prose with its facts and ratings; style settings and
custom-instruction text are not exposed. Before prose is saved, the Coach sees
a fixed template in the Coach's Display language. Coach reads never generate
review prose.

```bash
export CHECKPOINT_REVIEW_AI_ENABLED=true
export CHECKPOINT_REVIEW_EVAL_REPORT=reports/checkpoint_review_eval.json
```

Check an existing report without loading a model:

```bash
.venv/bin/python tests/eval/run_checkpoint_review_evaluation.py \
  --check-report reports/checkpoint_review_eval.json
```

### Standalone `docker-compose.yaml` topology

This root Compose file is separate from the Contabo production stack. Production
uses `deploy/compose.server.yaml` as described in §14.

```yaml
services:
  mayos-api:
    build: { context: ., dockerfile: Dockerfile }
    container_name: mayos_api
    restart: unless-stopped
    stop_grace_period: 60s
    command: ["uvicorn", "svc.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
    ports: ["8000:8000"]
    volumes:
      - ./db:/app/db
      - ./logs:/app/logs
    environment:
      - LLM_API_KEY=${LLM_API_KEY:?set LLM_API_KEY in environment}
      - LLM_API_BASE=${LLM_API_BASE:-https://api.deepinfra.com/v1/openai}
      - LLM_MAX_CONCURRENT=${LLM_MAX_CONCURRENT:-1}
      - EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
      - ARABIC_EMBEDDING_MODEL=intfloat/multilingual-e5-small
      - MODEL_DEVICE=cpu
      - JWT_SECRET=${JWT_SECRET:?set JWT_SECRET in environment}
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/healthz"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 120s

  cloudflared:
    image: cloudflare/cloudflared:2026.10.7
    container_name: mayos_tunnel
    restart: unless-stopped
    command: tunnel --no-autoupdate --url http://mayos-api:8000
    depends_on: [mayos-api]
```

### Cloudflare Tunnel Operations

```bash
docker compose up -d
docker compose logs cloudflared | grep -o 'https://.*\.trycloudflare\.com'   # public link
docker compose down
```

---

## 5. Cold-Start Database Provisioning Sequence

Before the first launch, initialize the catalog and compute the semantic index. Both scripts run inside the image; run them through the **API** service so the environment matches production:

```bash
# Step 1: schema + relational exercise data from CSV
docker compose run --rm mayos-api python scripts/intialize_db.py

# Step 2: 384-d normalized embeddings + vec_exercises index
docker compose run --rm mayos-api python scripts/seed_vectors.py
```

The account-recovery tables (`trainee_emails`, `password_reset_tokens`) and per-user schema are provisioned automatically on boot; no manual step is required.

The shared Food library also refreshes on every API startup: the boot sequence hashes the shipped Food inputs (`data/food_library.csv`, `food_portions.csv`, `food_curation.csv`, `food_recipes.csv`, `food_allergens.csv`, `food_vegan.csv`), compares the hash with the one recorded in the catalog's `food_library_meta` table, and re-runs the Food library seed only when they differ. Deploying an updated `data/food_curation.csv` (for example, newly reviewed staples) therefore reaches existing catalogs on the next restart without re-running the one-time initializer; unchanged inputs do no work, food ids are stable, and Player food logs and Personal foods are never touched. Missing input files (a partial deployment) are skipped with a startup warning. A catalog that ends up with foods but zero reviewed, visible staples logs a warning and reports `"food_staples": "missing"` in the `/readyz` details without failing readiness.

### Verification

```bash
docker compose run --rm mayos-api sqlite3 /app/db/catalog.db \
  "SELECT COUNT(*) FROM exercises; SELECT COUNT(*) FROM exercise_secondary_muscles;"
```

---

## 6. Hosted Chat Inference

The service applies `LLM_MAX_CONCURRENT` (default `1`) to blocking, async, and streamed calls. Tune it to the provider quota and service capacity. Player chat streaming uses `LLM_FIRST_TOKEN_TIMEOUT` (default `6` seconds) while waiting for the first model chunk and retries that same call up to `LLM_FIRST_TOKEN_MAX_ATTEMPTS` total attempts (default `2`, maximum `5`). Once a model chunk has arrived, the call is never restarted; later silence keeps the configured `LLM_STREAM_CHUNK_TIMEOUT` behavior. The deadline retry applies to player chat. Coach assistant streaming uses its separate service path. Configure outbound HTTPS access to the hosted OpenAI-compatible API.

## 7. Local Embedding Model

The `BAAI/bge-small-en-v1.5` ONNX model remains local for English clinical triage and Exercise library search, using configured CLS pooling. A second, separate ONNX model — `intfloat/multilingual-e5-small` (ADR 081) — backs the Arabic clinical semantic guard, using the ORT-optimized `onnx/model_O4.onnx` graph, mean pooling and the `query: ` task prefix the e5 family requires. The image bakes the `tokenizer.json`, `1_Pooling/config.json` and `sentence_bert_config.json` files for **both** models into `HF_HOME`; startup uses Hugging Face offline mode and does not fetch model files. Each runtime applies its own pooling, maximum sequence length and L2 normalization. `MODEL_DEVICE` (default `cpu`) is retained as a compatibility no-op because ONNX execution is CPU-only. Changing `EMBEDDING_MODEL` or `ARABIC_EMBEDDING_MODEL` requires baking that repo's files into the image as well.

The Arabic graph loads lazily on the first Arabic clinical query that reaches semantic evaluation, while the English BGE model and its anchor vectors load when `agent/clinical_guard` is imported. That first Arabic query bears the cold model load and any swap pressure. Measured in the `core.embeddings` process (both models; scoped to that interpreter, excluding the wider API process, so it proves no deployed headroom), the Arabic model adds ~581 MB resident / ~648 MB peak RSS on top of the ~260 MB English-only process, for a **~908 MB combined model-process peak**. When this was measured the API ran on Fly, where the owner kept the `shared-cpu-1x` Machine at 512 MB RAM with 512 MB swap, judging that the model-process peak fit. Fly was shut down on 2026-11-30 (#574); verify RSS and latency on the current server, because the measurement excludes the wider API process. The measured numbers and threshold calibration live in `docs/design-review/149/`.

## 8. Operational Observability, Auth Ops & Health Monitoring

### Telemetry

Turn latencies, Time-to-First-Token (TTFT), token counts, and generation throughput (TPS) stream out-of-band to `logs/mayos.log`:

```bash
# Real-time transaction telemetry
docker compose exec mayos-api tail -f /app/logs/mayos.log | grep "\[TELEMETRY\]"

# CPU thermal throttling / thread-contention alerts (fires below 8 TPS)
docker compose exec mayos-api grep "\[PERF DEGRADATION\]" /app/logs/mayos.log

# On-demand latency & throughput audit
docker compose exec mayos-api python scripts/check_engine_health.py
```

#### Stall recorder (#1134)

The API runs an in-process stall recorder by default (`svc/stall_recorder.py`).
When the event loop stalls for more than 1 s, the watcher thread itself wakes
more than 1 s late (`process pause`), or an HTTP request stays in flight for
more than 3 s before response headers start, it logs a `WARNING` record prefixed
with `[STALL_RECORDER]`. Each entry includes the event kind, elapsed time,
process CPU time, Linux host CPU steal/iowait share (when `/proc/stat` is
readable), in-flight request count and up to 10 `METHOD /route/template` ages,
and privacy-safe thread stacks (thread name plus shortened file, line, and
function name only — no source lines, local variables, raw paths, query
strings, headers, account ids, SQL, or tokens). On Linux, `cpu_by_thread=[...]`
lists up to five threads that used at least 0.05 s of CPU since the last
healthy baseline (highest first, with unknown threads shown as `native` and
each matching stack annotated with `cpu=...s`), and `gc=... gc_runs=...
gc_longest=.../genN` appears when Python garbage collection spent at least
0.05 s over that window. If threads that exited before sampling account for at
least 0.20 s of process CPU, `cpu_ended_threads=...s` reports that remainder
right after `cpu_by_thread`. Read them together: one thread with nearly all of the
pause means its stack names the cause, `gc` close to the pause means garbage
collection, and both small alongside high `host_iowait` points to the disk.
A `process pause` also carries `loop_gap`, the longest time the event loop went
without running (if it is small, only the recorder's own thread was late), and
`last_check`, how long the recorder's previous check took. `cpu_user` and
`cpu_system` split the process CPU, `page_faults=minor/major` and
`switches=voluntary/forced` count over the same window, and `host_busy` is the
share of the whole machine's CPU in use. Much `cpu_system` with many page faults
points to memory work in the kernel; many forced switches with a high
`host_busy` point to other programs on the server. High CPU on threads that do
almost nothing, with none of those, suggests the machine itself was held up:
`host_steal` can stay at 0 when the hypervisor does not report it.
In a `slow_request` entry, `process_cpu` and the host shares cover only the time
since the last healthy check (normally under a second);
`cpu_since_request_start` is the whole process's CPU over the request's life. It
leaves out the separate meal-builder processes.
Rate limits cap loop stalls
and process pauses at 1/min (20/hour) and slow requests at 1/route/10 min
(20/hour).

Read entries from the running container logs (each entry is a multi-line log
record; the indented lines below the `[STALL_RECORDER]` header are the thread
stacks):

```bash
sudo docker logs -t mayos-api-1 2>&1 | grep -A 200 "\[STALL_RECORDER\]"
```

A deploy replaces the `mayos-api-1` container and its container logs. Before
every swap (deploy, rollback or automatic restore, from the PC or from Discord),
`deploy_server.sh` therefore saves the old container's stall entries, and only
those, on the server as
`/opt/mayos/state/freeze-logs/stall-recorder-<image tag>-<UTC time>.log`. The
newest 30 files are kept. A failed save prints a warning and does not stop the
deploy.

To turn the recorder off completely (no watcher thread, no heartbeat task, and
pass-through middleware), set `MAYOS_STALL_RECORDER=false` (or `0`, `off`,
`no`) in `/opt/mayos/.env` and restart the API. It also stays off automatically
when `SKIP_LLM_LOAD=true`.

By default the API also calls `gc.freeze()` after lifespan startup (following
one full collection) and again once the food-search and onboarding-choices
warmup loops finish their first run, keeping long-lived process objects out of
later full garbage collections. Set `MAYOS_GC_FREEZE=false` (or `0`, `off`,
`no`) in `/opt/mayos/.env` and restart the API to disable GC freezing (it also
stays off when `SKIP_LLM_LOAD=true`).

### Password & Account Recovery Operations

```bash
# Operator reset (revokes ALL sessions for that ledger; no email required)
docker compose exec mayos-api python scripts/reset_password.py <trainee_id>

# Custom storage locations (native runs)
python scripts/reset_password.py <trainee_id> \
  --catalog db/catalog.db --users-dir db/users --backups-dir db/backups
```

Reset emails are sent via SMTP when configured; with `SMTP_HOST` unset, links are logged to `logs/mayos.log` (console-dev mode — never leave this unset on a shared host). The full auth specification is in [`AUTHENTICATION.md`](AUTHENTICATION.md).

### Health Endpoints

| Endpoint | Meaning |
| :--- | :--- |
| `GET /healthz` | Liveness; `draining` once shutdown begins. **`model: false` only means eager warmup was skipped — the model still lazy-loads on first inference** |
| `GET /readyz` | Readiness; `503` until model warmup and catalog init complete |

---

## 9. Backup, Disaster Recovery & WAL Checkpointing

User accounts are isolated SQLite files (`db/users/<trainee_id>.db`) in WAL mode; the shared catalog (`db/catalog.db`) additionally holds account-recovery identity. Backups require consistent point-in-time snapshots, so the daily job snapshots every database with the SQLite backup API (`sqlite3.Connection.backup()`) rather than copying files: a file copy of a WAL database can capture a torn state or miss committed pages still in the `-wal` file.

### 1. Daily online backups (issue #41)

One job backs up the catalog and **every ledger of a live account** into a per-day directory:

```
db/backups/daily/<YYYYMMDD>/catalog.db        # whole catalog + account/recovery identity
db/backups/daily/<YYYYMMDD>/ledgers/<id>.db   # one consistent copy per live-account ledger
```

Ledger copies live under the snapshot's `ledgers/` subdirectory so a ledger id
of `catalog` can never collide with the catalog copy, and a restore never writes
a ledger over the live catalog.

* **Online and consistent.** Each file is written with `Connection.backup()` while the service keeps serving; no checkpoint-and-copy step is needed.
* **Runs in the API container.** The job is scheduled in-process in the always-on FastAPI writer, once at startup and every `MAYOS_DAILY_BACKUP_INTERVAL_SECONDS` (default `3600`; `0` disables). It never runs on a detached scheduled Machine, which cannot mount `/data` (see [§10](#10-flyio-closed-trial-api-deployment-fastapi-only)). Force a pass with `scripts/backup_now.py`.
* **Retriable and idempotent.** A run stages into a hidden temp directory and atomically renames it into place; a failure publishes nothing, and the same day can be retried. A valid snapshot for the current UTC day is left alone, so the hourly default just retries a failed day sooner rather than making extra copies. A deletion landing mid-run is detected under the catalog lock before the rename, so its staged ledger copy is dropped rather than republished.
* **Bounded retention.** Local snapshots, and R2 snapshots when configured, older than `MAYOS_BACKUP_RETENTION_DAYS` (default `30`, clamped to `1..30`) are pruned. The 30-day ceiling exists because ADR 015 discloses that a **restricted whole-catalog recovery backup may retain deleted rows for up to 30 days** — a longer window would exceed what users were told.
* **`deletions.db` is never inside a snapshot.** It is the durable record (ADR 015/039) that keeps a restored catalog from resurrecting a deleted account. The daily job deliberately does not copy it; keep it backed up append-only and separately (below).

### 1a. Off-site copy in Cloudflare R2 (issue #164)

The in-process daily job also copies each completed local snapshot to a private
Cloudflare R2 bucket through its S3-compatible API. In the Cloudflare dashboard,
create the bucket and leave public access disabled, then create an R2 API token
with **Object Read & Write** permission scoped to that bucket only. Use the S3
endpoint shown by Cloudflare for the account (or the jurisdiction-specific
endpoint for a jurisdictional bucket). MAYOS configures the S3 client with
region `auto`.

Add these four settings to the server's root-only `/opt/mayos/.env`, then
restart the API ([§10](#10-api-operations-on-the-production-server)); the API
key and secret are the R2 token's Access Key ID and Secret Access Key:

```bash
R2_ENDPOINT=https://ACCOUNT_ID.r2.cloudflarestorage.com
R2_BUCKET=YOUR_BUCKET_NAME
R2_ACCESS_KEY_ID=YOUR_ACCESS_KEY_ID
R2_SECRET_ACCESS_KEY=YOUR_SECRET_ACCESS_KEY
```

Replace the example values with the bucket name, endpoint, and token credentials
from Cloudflare.

The remote layout is `daily/<YYYYMMDD>/catalog.db` plus
`daily/<YYYYMMDD>/ledgers/<id>.db`. `_COMPLETE.json` is written last; a date
without it is incomplete and is ignored by restore. Failed remote uploads are
logged without credentials, do not affect the local snapshot or API, and are
retried by the next daily-job pass. If any of the four secrets is unset, startup
logs once that R2 backups are disabled; local daily backups continue normally.

To verify a pass, run `python scripts/backup_now.py` in the API container, check
the completion result in `sudo docker logs mayos-api-1`, then open the bucket in the Cloudflare
dashboard and confirm today's `daily/<YYYYMMDD>/` contains `_COMPLETE.json`,
`catalog.db`, and the `ledgers/` directory. An existing marker means the date
is already complete; retrying the command safely finishes a partial date.

To restore a selected R2 date on the server, download it into `/data/backups`
and schedule the existing boot-time restore flow, then restart the API
([§10](#10-api-operations-on-the-production-server)):

```bash
sudo docker exec mayos-api-1 python scripts/restore_backup.py --r2 20260929 --on-next-boot
```

Then follow the pending-restore and readiness checks in [§10.7](#107-daily-backups-and-restore-issue-41).
`--r2 YYYYMMDD` without `--on-next-boot` downloads and restores immediately
while the API is stopped; the operator needs R2 access for the download. Both
paths keep the current `deletions.db`, replay its records, and quarantine
restored ledgers without a live account. The R2 copy of
each deleted account's ledger is removed from every date; replay retries that
cleanup. Restricted whole-catalog copies can still contain deleted catalog rows
for up to the disclosed 30-day recovery window, and the durable deletion record
must remain separately protected and append-only.

The API removes the local ledger and local snapshot copies during deletion.
R2 ledger cleanup is queued in the durable deletion record and performed by
startup or the hourly deletion replay; an R2 failure leaves that cleanup pending
for another replay.

R2 downloads are temporary restore work files under
`/data/backups/r2-restore/`. An immediate restore removes its downloaded copy
after the attempt, whether it succeeds or fails. A boot-scheduled restore keeps
the copy until boot applies it, then removes it; if apply fails, the next boot
fetches a fresh copy from R2 before retrying.

> **Disclosure text (ADR 015).** Restricted whole-catalog recovery backups may
> retain deleted rows (for example, an account's former catalog row) for up to
> **30 days** after deletion, as disclosed to users. User-specific copies are
> removed with the account: the live ledger, its `db/backups/<ledger>/`
> migration snapshots, **and its copy inside every local and R2 daily snapshot** are deleted.
> The catalog rows inside whole-catalog snapshots are the documented exception.

### 2. Durable deletion record (outside every snapshot)

Back the deletion record up on its own, append-only; never roll it back:

```bash
# Append-only copy, kept apart from the catalog archive.
cp ./db/deletions.db "/backups/deletions/deletions_$(date +%Y%m%d_%H%M%S).db"
```

> **Why `deletions.db` must outlive the catalog snapshot (ADR 015/039).** The
> durable deletion record is what stops a restored catalog from resurrecting an
> account its owner deleted. It deliberately lives beside the catalog but outside
> every snapshot. Restoring it alongside the catalog (or restoring an older copy
> over the live one) can undo deletions. The restore procedure below therefore
> keeps the **current** `deletions.db` and replays it.

### 3. Migration Snapshots (ADR 005)

Lazy schema migrations already produce **atomic online snapshots** via `sqlite3.Connection.backup()` into `db/backups/<user>/`, with a 3+1 retention policy (three rolling session snapshots + one immutable pre-migration snapshot). These are per-ledger and are removed with the account.

### 4. Restoring from a daily snapshot

**Immediate (local/offline) restore.** When the API is stopped and holds no
catalog, restore the snapshot directly; `restore_daily_backup` already reapplies
the current deletion record:

```bash
docker compose down

# Restore the chosen snapshot into the live data dir and replay deletions.
python scripts/restore_backup.py --latest \
  --catalog db/catalog.db --users-dir db/users --backups-dir db/backups

docker compose up -d
```

An explicit `python scripts/reapply_deletions.py --catalog db/catalog.db
--users-dir db/users --backups-dir db/backups` pass afterwards is optional — it
is a belt-and-braces confirmation only, because `restore_backup.py` already ran
the full replay.

**Boot-time restore (production server).** The API container is the only
writer of `/data`, and restoring while it serves is unsafe. Schedule the restore
instead; the API applies it at the next boot, before it serves (see
[§10.7](#107-daily-backups-and-restore-issue-41)):

```bash
sudo docker exec mayos-api-1 python scripts/restore_backup.py --latest --on-next-boot
# then restart the API — see §10.7.
```

`scripts/restore_backup.py` restores `catalog.db` in place and writes the
snapshot's ledgers into `db/users/`, then calls the full deletion replay
(`reapply_deletions()`). A ledger newer than the engine's target schema is
refused with a clear upgrade message; an older one migrates automatically with a
snapshot taken first.

**Orphaned ledgers.** An account created *after* the snapshot has no row in the
restored catalog, so its `db/users/<id>.db` would strand its username (registration
refuses a username whose ledger exists, and there is no account to log in to or
delete). After the replay, the restore moves every live ledger file (and its
`-wal`/`-shm`) not owned by a live account in the restored catalog into
`db/backups/restore-orphans/<timestamp>/` — **moved, not deleted**, so the owner
can recover it, and pruned by the same bounded retention as daily snapshots. The
moved ids are reported in the restore summary, and the username can then be
registered again.

**The replay force-deletes every recorded account.** If the restored catalog
reintroduced a deleted account, its row is forced back to `status='deleted'`
(epoch bumped, relationships ended/cleared) and its ledger and
`db/backups/<ledger_id>/` are removed again. This is automatic at service
startup too (an incremental replay), but the explicit full replay after a
restore is the guaranteed path because a restored catalog may postdate the
records' `applied_at` markers. If a deleted username now points at a new
account, the replay keys on the immutable `account_id`, so the new account is
untouched. See ADR 039.

### 5. Dry-checking a snapshot

`db/backups/daily/<date>/` is an ordinary SQLite tree; inspect it without
touching the live data:

```bash
sqlite3 db/backups/daily/20260928/catalog.db "SELECT COUNT(*) FROM exercises;"
sqlite3 db/backups/daily/20260928/ledgers/<ledger_id>.db "PRAGMA user_version;"
```

---

## 10. API operations on the production server

Production runs on the Contabo server behind a Cloudflare Tunnel; §14 covers
deploys, rollback and staging, and [SERVER_SETUP.md](SERVER_SETUP.md) covers
provisioning. The API runs as one Uvicorn worker in the `mayos-api-1`
container (Compose project `mayos`, image built from `Dockerfile.fly` and
`requirements-fly.txt`), with the data root bind-mounted at `/data`. SQLite has
a single writer, so this container is the only process that writes `/data`.

Operator commands below run on the server as the admin user. Settings and
secrets live in the root-only `/opt/mayos/.env`; after changing it, restart the
API so the container reads it again:

```bash
sudo docker compose -f /opt/mayos/app/deploy/compose.server.yaml \
  --env-file /opt/mayos/.env --env-file /opt/mayos/app/deploy/.image.env \
  -p mayos up -d --no-build api
curl -fsS https://api.mayos.online/readyz
```

Fly.io ran the closed trial until the move on 2026-11-08 (#378) and was shut
down on 2026-11-30 (#574).

### 10.2 Persistent data root

`MAYOS_DATA_DIR=/data` is set by `deploy/compose.server.yaml`. Every storage default in
`database/database_manager.py` derives from it, so boot, seeding, the reset CLI,
and normal requests all use the volume:

```
/data/catalog.db      # shared catalog + account/recovery identity
/data/deletions.db    # durable account-deletion records (outside catalog snapshots)
/data/users/<id>.db   # per-account ledgers (WAL)
/data/backups/<id>/   # migration/rolling snapshots
/data/backups/daily/<YYYYMMDD>/  # daily catalog + live-account ledger snapshots (#41)
/data/backups/restore-orphans/<ts>/  # ledgers stranded by an older-snapshot restore (#41)
```

The deletion-record path is overridable with `MAYOS_DELETIONS_DB` (or the
`deletions_path` constructor argument); it defaults to `deletions.db` beside the
catalog, so it lives on the same durable volume and is removed/restored with it.
Account deletion removes the account's ledger plus `backups/<id>/` and writes to
this file; every startup replays it (ADR 039).

`MAYOS_REQUIRE_PERSISTENT_DATA=true` makes `validate_data_root()` fail closed when
`/data` is missing, not a directory, not writable, or not a real mount, and
`DatabaseManager.__init__` runs the same check before any `mkdir` or SQLite open.
Because several `agent/*` modules construct `DatabaseManager` at import time,
there are two possible failure modes when the volume is not ready:

- **Import/startup failure:** the process may fail while importing `svc.app`,
  before the FastAPI lifespan runs. The container then crash-loops and never serves
  `/readyz` at all.
- **Running but not ready:** if the process does reach the lifespan, storage
  validation marks it not-ready; `/readyz` returns 503 and any request that
  lazily builds the manager fails instead of creating the catalog or ledgers.

Either way, no catalog or ledger is written to the container's ephemeral
filesystem. Unset in local development, so the repo `./db` layout is unchanged.

### 10.4 One-time catalog init + vector seed (inside the API container)

Seed a new data root through the running API container, which owns `/data`:

```bash
sudo docker exec mayos-api-1 python scripts/intialize_db.py --seed-only
sudo docker exec mayos-api-1 python scripts/seed_vectors.py
```

`--seed-only` honors `MAYOS_DATA_DIR` and skips the script's local self-test
rows (no `test_user` ledger or throwaway session/set/vector). The initializer
defaults to `data/processed_exercises.csv` and exits with an error before any
database work when that file is missing; it never falls back to the
`tests/fixtures` catalog. `SEED_CSV_PATH` is the only override and exists for
deliberate input. Re-running the initializer is safe: seed rows are upserted
by exercise ID, and rows outside the seed source are retained. `/readyz` does
not check exercise or vector row counts, so verify the catalog (§10.5) before
giving the hostname to users.

### 10.5 Verification (run these before calling it live)

1. **Container healthy:** `sudo docker ps` shows `mayos-api-1` up and healthy.
2. **Data root mounted:** `sudo docker exec mayos-api-1 df -h /data` shows the server's data disk.
3. **HTTPS health:** `curl -fsS https://api.mayos.online/healthz` and
   `curl -fsS https://api.mayos.online/readyz` return 200; `/readyz` details
   report `storage: true`.
4. **Catalog seeded:** `sudo docker exec mayos-api-1 python -c "import sqlite3; print(sqlite3.connect('/data/catalog.db').execute('SELECT COUNT(*) FROM exercises').fetchone()[0])"`
   prints a non-zero count.
5. **Catalog media:** `https://api.mayos.online/media/images/<image_path>` and
   `https://api.mayos.online/media/videos/<gif_path>` return 200 with
   `image/jpeg` and `image/gif` (take the paths from the `exercises` table's
   `image_path` and `gif_path`); the route is public and streams from the private
   R2 bucket, so no `Authorization` header is needed.
6. **App round-trip over HTTPS:** register → login → chat SSE against
   `api.mayos.online` from the Android client.
7. **Restart persistence:** record the exercise count and `ls -la /data/users`,
   restart the API (§10), and confirm both are unchanged.

If `/readyz` returns 503, or the container never becomes healthy, read
`sudo docker logs mayos-api-1` for the cause, including storage validation
failures and model warmup failures.

### 10.6 Operator password reset

```bash
sudo docker exec mayos-api-1 python scripts/reset_password.py <trainee_id>
```

The CLI inherits `MAYOS_DATA_DIR` from the container and writes to `/data`, so the
reset lands on the same catalog/ledger the API uses.

### 10.6a Coach invites for new Accounts

The owner can issue a Coach invite before the person has an Account. Run the
existing CLI in new-account mode with the username the person should use:

```bash
sudo docker exec mayos-api-1 python scripts/issue_coach_invite.py <new-username> --new-account
```

The code is printed once; only its SHA-256 hash is stored. The default lifetime
is 24 hours, with a 5-minute minimum and 7-day maximum. The username remains
unavailable to registration without the matching code until the invite expires.
The person opens **Create account**, chooses **I have a coach invite code**,
enters the held username and code, then completes the recovery-email gate. Their
Account has both Player and Coach capabilities and opens in Coach mode on Roster
without player intake. The existing command without `--new-account`, and the
owner dashboard's Invites page, continue to issue account-bound Coach invites
for existing Accounts.

### 10.7 Daily backups and restore (issue #41)

The daily backup job runs **in-process in the API container** (once at startup,
then every `MAYOS_DAILY_BACKUP_INTERVAL_SECONDS`, default `3600`; `0` disables),
writing consistent SQLite snapshots to `/data/backups/daily/<YYYYMMDD>/` and,
when R2 is configured, uploading a completed copy to the bucket described in
[§9.1a](#1a-off-site-copy-in-cloudflare-r2-issue-164). It creates
at most one snapshot per UTC day, so the hourly default only retries a failed day
sooner. Retention for local and configured R2 snapshots is
`MAYOS_BACKUP_RETENTION_DAYS` (default `30`, clamped to `1..30`); the 30-day
ceiling matches ADR 015's disclosed restricted whole-catalog recovery window.
`/data/deletions.db` is never copied into a snapshot.

```bash
# Force one now (safe if today's snapshot already exists).
sudo docker exec mayos-api-1 python scripts/backup_now.py
sudo docker exec mayos-api-1 ls -la /data/backups/daily

# Schedule a restore of the newest snapshot; it applies on the next boot.
sudo docker exec mayos-api-1 python scripts/restore_backup.py --latest --on-next-boot
sudo docker restart mayos-api-1
```

`--on-next-boot` only validates the snapshot and atomically writes
`/data/backups/restore-pending.json`. The API's next boot applies it
**before it serves** (before readiness goes green): it restores `catalog.db` and
the snapshot's ledgers in place, runs the full deletion replay against the
current `/data/deletions.db`, quarantines any ledger stranded by the older
snapshot, then removes the marker. If the restore fails, the API **stays
not-ready with the marker still in place** and the failure logged loudly, so a
half-restored catalog is never served. The operator fixes the cause and restarts
the API; the boot retries and clears the marker on success. Verify after the
restart:

```bash
curl -fsS https://api.mayos.online/readyz          # must return 200
sudo docker exec mayos-api-1 ls /data/backups/restore-pending.json   # must be absent
```

`scripts/restore_backup.py` (without `--on-next-boot`) still restores
immediately for local/offline use, keeping the current `/data/deletions.db`. See
[§9](#9-backup-disaster-recovery--wal-checkpointing) for the full procedure and
the deletion-replay guarantees.

### 10.7a Backfill daily activity counts (#1136)

Run `scripts/backfill_account_activity.py` inside the API container beside the
live API to populate past UTC days in `account_daily_activity` from the daily
catalog snapshots and live ledgers. It opens backups and ledgers read-only,
skips today (UTC), never overwrites live counts, is safe to run more than once,
and prints aggregate totals only:

```bash
sudo docker exec mayos-api-1 python scripts/backfill_account_activity.py --dry-run
sudo docker exec mayos-api-1 python scripts/backfill_account_activity.py
```

### 10.8 Exercise catalog pictures and GIFs served by `/media` (issues #161, #53, #165)

The app's exercise cards and exercise-detail screen continue to use the same
public `GET /media/<image_path>` route (`svc/routers/media.py`). The route
streams the object from the private R2 bucket configured for off-site backups,
under a separate `media/` prefix. A catalog path such as
`images/0001-2gPfomN.jpg` maps to the R2 object
`media/images/0001-2gPfomN.jpg`; `videos/0001-2gPfomN.gif` maps to
`media/videos/0001-2gPfomN.gif`. The API streams the bytes, returns ETag and
Last-Modified validators, and applies a one-day cache header with
`stale-while-revalidate`. Conditional requests return 304 without streaming
the body. The bucket remains private with public access disabled;
the API's public `/media` route exposes only approved image/GIF paths, and
backup objects remain under `daily/`.

The route needs no auth and sends no per-player data. It only serves `.jpg` or
`.jpeg` paths under `images/` and `.gif` paths under `videos/` from R2. In local
development and tests, when R2 is not configured, it falls back to the existing
local `data/` and `dataset/` files. When R2 is configured, a missing object
returns 404 instead of silently falling back to a local copy.

- **The media is uploaded separately.** `.dockerignore` excludes
  `data/images/` (~12 MB, 1,324 JPEGs) and `data/videos/` (~126 MB, 1,324 GIFs)
  from the image build context. `Dockerfile.fly` has no media `COPY` lines, returning
  the build context to about 12 MB. The files remain local operator inputs and
  must be present for upload, but no longer travel with each deploy.
- **R2 configuration and privacy.** Media uses the same named R2 settings and
  private bucket as #164: `R2_ENDPOINT`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, and
  `R2_SECRET_ACCESS_KEY`. The uploader and API reuse the shared R2 client
  construction. Keep the bucket's public access disabled; do not put media in
  the `daily/` backup namespace.
- **Upload once and whenever media changes.** Give the local shell the same
  four settings (for example from an untracked `.env` file), then run a dry run
  followed by the upload:

  ```bash
  set -a
  . ./.env
  set +a
  .venv/bin/python scripts/upload_media_to_r2.py --dry-run
  .venv/bin/python scripts/upload_media_to_r2.py
  ```

  The script uploads `data/images/` and `data/videos/` to `media/images/` and
  `media/videos/` with `image/jpeg` / `image/gif` content types and a one-day
  `Cache-Control` max-age plus `stale-while-revalidate`. It records each object's
  SHA-256 in metadata and skips it on a rerun when both that digest and object
  size match. The local `.env` must not
  be committed. The server's `/opt/mayos/.env` must already have the four settings from §1a.
- **Deploy after the upload.** Upload before the first deployment of this
  version, and repeat the upload before deploying any changed media files.
  Deploy as in [§14](#14-production-server-deployment-380).

- **Credit is required.** Gym visual's terms apply to this media: every use
  carries "© Gym visual — https://gymvisual.com/" and the media is never shown
  larger than its native 180×180 (the exercise-detail hero caps its box at
  180 dp; Settings → About → Credits holds the full notice). The provenance
  record and the 2026-09-29 decision to display it pending MAYOS's own licence
  are in `docs/design-review/53/MEDIA-PROVENANCE.md`. The app's kill switch is
  `--dart-define=MAYOS_EXERCISE_MEDIA=false`.
- **Only `data/processed_exercises.csv` remains in the build context.** The
  other files under `data/` stay excluded, including `data/exercises.json`,
  `data/exercises.csv`, the databases, and the media.
- **Verify the deployed media.** Take a real `image_path` and `gif_path` from
  the catalog (see §10.5) and request each URL:

  ```bash
  curl -fsS -o /dev/null -w '%{http_code} %{content_type}\n' \
    "https://api.mayos.online/media/images/<image_path>"
  curl -fsS -o /dev/null -w '%{http_code} %{content_type}\n' \
    "https://api.mayos.online/media/videos/<gif_path>"
  ```

  Expect `200 image/jpeg` and `200 image/gif`. An absent R2 object returns 404;
  an R2/provider error returns 503. There is no bearer token requirement.
- **Rollback.** If a new release cannot serve the media, roll back to the
  previous image with `deploy/deploy_server.sh rollback <previous tag>`
  ([§14](#14-production-server-deployment-380)). Keep the R2 objects in place.

### 10.9 Password reset: App Link and hosted fallback (issue #38, ADR 037)

The owned API hostname is `api.mayos.online`, served through the server's Cloudflare Tunnel ([§14](#14-production-server-deployment-380)). The old `mayos-api.fly.dev` hostname stopped serving when Fly was shut down on 2026-11-30 (#574).

The reset email links to `<RESET_LINK_BASE_URL>/reset-password?token=…`. When the
app is installed, Android opens that https URL as an **App Link** directly in the
app; otherwise the API's hosted page at the same path completes the reset in a
browser.

**One host, three places.** In production the hostname must be identical in:

1. `RESET_LINK_BASE_URL` (the link the API emails),
2. the Android App Link intent-filter host (`-PappLinkHost`, default
   `api.mayos.online`), and
3. the host serving `/.well-known/assetlinks.json` (the same API).

A mismatch (for example an `app` redirect, www, or a different region hostname)
breaks verification or the link.

**Required configuration/secrets in the server's `/opt/mayos/.env`**
(Compose derives `RESET_LINK_BASE_URL` from `MAYOS_API_HOSTNAME`):

| Name | Value | Notes |
| :--- | :--- | :--- |
| `RESET_LINK_BASE_URL` | `https://api.mayos.online` | Reset-link / App Link base. No `UI_BASE_URL` fallback; unset ⇒ localhost dev base |
| `ANDROID_APP_PACKAGE` | `com.mayos.mayos_mobile` | Defaults if unset |
| `ANDROID_APP_SHA256_CERT_FINGERPRINTS` | comma-separated SHA-256 | Upload key **and** Play App Signing cert; case/colons optional, normalised; none ⇒ 404 |
| `SMTP_HOST` | SMTP relay host | **Unset ⇒ console-dev** (reset links only logged; unsafe on a shared host) |
| `SMTP_PORT` | `587` | |
| `SMTP_USE_TLS` | `true` | `false` uses implicit TLS |
| `SMTP_USER` / `SMTP_PASSWORD` | relay credentials | Optional for an unauthenticated relay |
| `SMTP_FROM` | from address | Defaults to `no-reply@mayos.local` |

```bash
# Reset-link base (must equal the -PappLinkHost used for the Android build);
# Compose sets RESET_LINK_BASE_URL=https://${MAYOS_API_HOSTNAME}.
MAYOS_API_HOSTNAME=api.mayos.online

# App Link association (no fingerprint => assetlinks.json returns 404).
ANDROID_APP_SHA256_CERT_FINGERPRINTS=AA:BB:CC:…,DD:EE:FF:…

# Outbound email (required for the reset mail to actually send).
SMTP_HOST=<smtp-host>
SMTP_USER=<smtp-user>
SMTP_PASSWORD=<smtp-password>
SMTP_FROM=<from-address>
# Optional: SMTP_PORT, SMTP_USE_TLS.
```

**Get the signing-cert SHA-256 fingerprint(s):**

```bash
# Debug/local upload key:
keytool -list -v -keystore ~/.android/debug.keystore \
  -alias androiddebugkey -storepass android -keypass android | grep SHA256

# Release/upload keystore:
keytool -list -v -keystore <upload-keystore.jks> -alias <alias> | grep SHA256

# Play App Signing (the cert Play re-signs with for installs):
# Play Console -> your app -> Release -> Setup -> App signing -> SHA-256
```

Include **both** the upload key and the Play App Signing certificate when
distributing through Play, so debug/CI installs and Play installs both verify.

**Android build:** the App Link host is injected at build time (default
`api.mayos.online`, matching `RESET_LINK_BASE_URL`). Build with the same host:

```bash
cd mobile
GOOGLE_WEB_CLIENT_ID="<web-client-id>.apps.googleusercontent.com"
POSTHOG_CLIENT_KEY="phc_<public-project-key>"   # release builds only
flutter build appbundle --release -PappLinkHost=api.mayos.online \
  --dart-define=MAYOS_API_BASE_URL=https://api.mayos.online \
  --dart-define=GOOGLE_WEB_CLIENT_ID="$GOOGLE_WEB_CLIENT_ID" \
  --dart-define=POSTHOG_CLIENT_KEY="$POSTHOG_CLIENT_KEY"
# or: flutter build apk --debug -PappLinkHost=api.mayos.online \
#   --dart-define=GOOGLE_WEB_CLIENT_ID="$GOOGLE_WEB_CLIENT_ID"
```

**Verify the association** (after the app is installed on a device/emulator):

```bash
# The API must serve the statement with the configured fingerprints:
curl -fsS "https://api.mayos.online/.well-known/assetlinks.json"

# Android must list and have verified the domain:
adb shell pm get-app-links com.mayos.mayos_mobile
adb shell pm verify-app-links --re-verify com.mayos.mayos_mobile
# To clear a cached failure after fixing fingerprints:
adb shell pm set-app-links --package com.mayos.mayos_mobile 0 all
```

**Manual round-trip checklist (deployed configuration — not yet run).** Run it
once for a **player account** and once for a **coach account** (an account with
both player and coach capabilities; the same app/login serves both):

1. From the app, choose **Forgot password?**, enter the account's recovery email,
   and submit. The same confirmation appears for any address (anti-enumeration).
2. Confirm the email arrives. The body must say the link opens the MAYOS app if
   installed, otherwise a secure web page, is single-use, and expires in the
   configured `RESET_TOKEN_TTL_MINUTES`; the link is
   `https://api.mayos.online/reset-password?token=…`.
3. Sign in to the account on a device first (tick **Keep me signed in** to cover
   the remember-me session) so there is a live session to revoke.
4. With the app installed, open the link: it opens **Reset password** with the
   code prefilled. Uninstall the app and open the same link to check the hosted
   page instead (the URL bar must drop the `token` query immediately, and the
   page must never log/show the token).
5. Set a new password. The old password is rejected; the pre-reset sessions are
   rejected `401` — both the normal bearer token **and** the remember-me token
   (ADR 010); login with the new password succeeds and the account keeps its
   capabilities (a coach still shows the coach console).
6. Re-open the same link (or reuse the token via `POST /auth/reset-password`):
   it fails with the single generic error and changes nothing.
7. Confirm no access-log line contains the token
   (`sudo docker logs mayos-api-1 2>&1 | grep reset-password` shows `token=[REDACTED]`), and the hosted
   response carries `Cache-Control: no-store` and `Referrer-Policy: no-referrer`.

### 10.10 Product emails and unsubscribe (#1206)

Optional **Product emails** are separate from account emails (password resets,
verification codes, security and assignment notices) and one-off service notices
sent through `scripts/announce_move.py` (`send_announcement_email`).

* **Required send path:** every product email **must** be sent through
  `service.email_sender.send_product_email(...)`. It checks
  `product_email_consent` at send time, refuses to send when consent is missing
  or when a public `https://` `RESET_LINK_BASE_URL` is not configured outside
  development, appends a localized unsubscribe link to the body, and sets the
  RFC 8058 `List-Unsubscribe` and `List-Unsubscribe-Post: List-Unsubscribe=One-Click`
  headers.
* **Admin contact CSV:** the owner dashboard export at
  `/admin/product-email-contacts.csv` stays available for review, but product
  emails must not be sent directly from that CSV outside `send_product_email`.
* **Unsubscribe endpoint:** `GET /email/unsubscribe?token=…` renders a public,
  logged-out confirmation page (`Cache-Control: no-store`,
  `Referrer-Policy: no-referrer`, `noindex`) without changing state so mail
  scanners cannot unsubscribe recipients. `POST /email/unsubscribe` (from the
  page button or an RFC 8058 one-click `List-Unsubscribe=One-Click` POST) turns
  product emails off idempotently, and `token=` query parameters are redacted
  from access logs.

### 10.11 Android release for the Play closed trial (issue #43)

The Android half of the closed trial ships from Play Console as a free,
invite-only closed track. The owner checklist — upload keystore and
`mobile/android/key.properties`, the signed `flutter build appbundle --release`,
Play App Signing plus both certificate fingerprints in
`ANDROID_APP_SHA256_CERT_FINGERPRINTS`, the privacy-policy and account-deletion
URLs, the Data safety answers, content rating, and target audience — lives in
**[docs/PLAY_RELEASE.md](PLAY_RELEASE.md)**; this runbook only owns the API side
(`PRIVACY_CONTACT_EMAIL`, `GET /privacy`, `GET /account/delete-request`).

Two URLs must be live before the listing can be completed:

```bash
curl -sI https://api.mayos.online/privacy                     # 200, cacheable
curl -sI https://api.mayos.online/account/delete-request      # 200, no-store
```

The release build fails with a clear message (not a debug signature) when
`mobile/android/key.properties` is missing; debug builds and `flutter test` are
unaffected.

## 11. Web App on Cloudflare Pages (issues #129, #130; ADR 048)

The static landing page is served at `https://mayos.online/` and the Flutter
web app at `https://mayos.online/app/`; the API is `https://api.mayos.online`.
`www.mayos.online` and `mayos.pages.dev` redirect to `https://mayos.online`;
the Pages origin was removed from Google OAuth on 2026-12-02 (#554). One-time account, token, project
and origin setup: [CLOUDFLARE_PAGES_SETUP.md](CLOUDFLARE_PAGES_SETUP.md).

**Deploy** (from a machine with Flutter and Node; token and account ID from your
own environment, never the repo):

Keep the deploy inputs in a private env file outside the repo,
`~/.config/mayos/web.env` (mode 600; another path via `MAYOS_WEB_ENV`):

```bash
CLOUDFLARE_API_TOKEN="<token>"
CLOUDFLARE_ACCOUNT_ID="<account id>"
GOOGLE_WEB_CLIENT_ID="<web-client-id>.apps.googleusercontent.com"
POSTHOG_CLIENT_KEY="phc_<public-project-key>"
```

```bash
scripts/deploy_web.sh             # production
scripts/deploy_web.sh --preview   # preview URL, production untouched
```

The script sources that file when it exists (values already exported in the
shell win, so `POSTHOG_CLIENT_KEY= scripts/deploy_web.sh` builds without
analytics) and warns when a production build lacks `GOOGLE_WEB_CLIENT_ID` or
`POSTHOG_CLIENT_KEY`.

The script runs `flutter build web --release --no-web-resources-cdn
--pwa-strategy=none` with `--dart-define=MAYOS_API_BASE_URL=https://api.mayos.online`
(and `GOOGLE_WEB_CLIENT_ID` and `POSTHOG_CLIENT_KEY` when set), then runs
pinned Workbox `generateSW` to produce the `/app/` worker and offline fallback
before assembling the landing page and Flutter app and deploying with Wrangler.
Flutter's built-in worker remains disabled. Workbox precaches the app bootstrap,
compiled code, manifests, icons, fonts, images, offline resources and the four
CanvasKit files used by this JavaScript build. It excludes `index.html`, debug
symbols, notices, Skwasm, Wimp and WebParagraph assets. Navigations use
NetworkOnly with a 10-second timeout and fall back to the cached offline page;
no worker route matches a cross-origin request, so API traffic is never cached.

| Input | Where | Purpose |
| :--- | :--- | :--- |
| `MAYOS_API_BASE_URL` dart-define | build | API origin; release builds require https |
| `GOOGLE_WEB_CLIENT_ID` dart-define | build | Google sign-in web client (#112, #115) |
| `POSTHOG_CLIENT_KEY` dart-define | release build | Public PostHog EU project key; omitted or blank disables the Flutter client. Debug and profile builds never initialize it. |
| `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` | operator env | wrangler auth |
| `PAGES_PROJECT` | operator env | default `mayos` |
| `UI_BASE_URL` | API server env ([§14](#14-production-server-deployment-380)) | must list https://mayos.online first, then the www and Pages transition origins |

**Checks** (#439). The script deletes `mobile/build/web` before building, then
`scripts/check_web_build.py local build/web` refuses to upload when a startup
file is missing or empty (`index.html`, `404.html`, `flutter.js`,
`flutter_bootstrap.js`, `main.dart.js`, `version.json`, `service-worker.js`,
`assets/AssetManifest.bin.json`, `assets/FontManifest.json`, the Material Icons
font, `canvaskit/canvaskit.{js,wasm}` and every font in `FontManifest.json`) and
names the file. A production deploy first uploads to the `preflight` preview
branch and runs `check_web_build.py live` against that deployment URL; only when
it passes does it upload to `main` (Pages reuses the uploaded files) and check
again. The live check fetches every startup file under `/app/` and fails on a
non-200, a wrong content type or any `.js`/`.json`/`.wasm`/font served as
`text/html`; requires `/app/assets/__deploy_probe__.json` to be a real 404 and
`/app/login` to serve the app page; and requires CSP, HSTS and `nosniff` on
`index.html`, `main.dart.js` and the 404. Any failure exits non-zero; a failed
`main` check prints the rollback steps below.

**Startup failure** (#439). `mobile/web/flutter_bootstrap.js` replaces the
splash with "Couldn't start MAYOS" and a Reload button when the Flutter loader
or engine initialization throws, when no first frame arrives within 20 s of the
engine being ready, or when startup as a whole passes 90 s. It logs the error to
the console and sends `web_startup_failed` to PostHog when PostHog is loaded. A
first frame that arrives after that still removes the screen and starts the app.

**Routing and headers.** `scripts/assemble_web.py` writes the deploy root's
`_redirects` and `_headers` (Flutter's copies are not nested under `/app/`):

* `_redirects`: generated from the app router (ADR 086): a 301 from each old
  app path to `/app/<path>`, and a 200 rewrite of each `/app/<route>` to the app
  page, so deep links and reloads work.
* Missing files under `/app/` get a real **404** with `mobile/web/404.html`
  (served as `/app/404.html`), never the app page, so a missing script, font or
  manifest fails loudly. The root has no `404.html`, so unknown root paths still
  get the landing page through Pages' default fallback (ADR 086).
* `_headers`: a strict CSP (self-hosted CanvasKit and assets, `wasm-unsafe-eval`
  for CanvasKit, the API origin in `connect-src`/`img-src`, Google sign-in script
  and frames), `Cross-Origin-Opener-Policy: same-origin-allow-popups` (never
  `same-origin`, it breaks Google sign-in), HSTS, `nosniff`,
  `Referrer-Policy: strict-origin-when-cross-origin`. Flutter's entry files are
  not content-hashed, so they are `no-cache`; `assets/` and `canvaskit/` cache for a day.
* If the API host changes, update both `MAYOS_API_BASE_URL` and the `_headers`
  CSP (the script refuses to build when they disagree).

**Rollback:** Cloudflare dashboard, Workers & Pages, the project,
**Deployments**, pick the previous good production deployment, then
**Rollback to this deployment**. `npx wrangler pages deployment list
--project-name mayos --environment production` lists them. (CLI alternative:
check out the earlier commit and rerun `scripts/deploy_web.sh`.)

**Verify:** the script's live checks cover the files, types, 404 and headers.
By hand: open `https://mayos.online/app/`, confirm the login screen renders with
no CSP errors in the browser console, open a deep app path such as
`/app/login` and reload (must still load), and sign in against
`https://api.mayos.online`.

## 12. Product analytics (PostHog) setup

ADR 040; event contracts in [ANALYTICS.md](ANALYTICS.md). Analytics stays off
everywhere until these keys are set, so this can be done at any time.

**Privacy policy.** The live policy (`docs/PRIVACY_POLICY.md`, served at
`/privacy`, version 1.13) names PostHog, the preserved historical opt-outs, and
the operational client connection-failure data;
keep it in step with ANALYTICS.md whenever what is sent changes. The served
page updates with the next production deploy (§14).

**1. PostHog project settings** (EU Cloud, project MAYOS):
- Project settings → **Discard client IP data: ON**.
- Session replay, autocapture, heatmaps and surveys: off (the app also turns
  them off in code).
- Note the **Project API key** (`phc_…`, public, ingestion only) and the
  **Project ID**.

**2. Personal API key** for person deletion (#95): avatar → Settings →
Personal API keys → Create — label `MAYOS server – person deletion`,
organization/project access **MAYOS only**, scopes **Person: Write** only
(`person:write`). It is a secret (`phx_…`): Fly only, never a client build,
never `.env`.

**3. Server (`/opt/mayos/.env`)** — they apply on the next API restart (§10):

```bash
POSTHOG_API_KEY=phc_<project-key>
POSTHOG_PERSONAL_API_KEY=phx_<personal-api-key>
POSTHOG_PROJECT_ID=<project-id>
```

`MAYOS_ENV=production` is set in the same file; `POSTHOG_HOST` and
`POSTHOG_API_HOST` default to the EU hosts.

**4. Clients (release builds only)** — the same public `phc_` key as a
dart-define, never read from the server:
- Web: `POSTHOG_CLIENT_KEY` in `~/.config/mayos/web.env`, then
  `scripts/deploy_web.sh` (section 11).
- Android: `--dart-define=POSTHOG_CLIENT_KEY=...` in the release build
  ([PLAY_RELEASE.md](PLAY_RELEASE.md), section 6).
Debug and profile builds never initialize PostHog.

**5. Local development** — leave `POSTHOG_API_KEY` blank in `.env` (or use a
separate "MAYOS dev" project's key) so local runs never send into trial data;
`MAYOS_ENV=development`.

| Variable | Where | Value |
| :--- | :--- | :--- |
| `POSTHOG_API_KEY` | server `.env` | Project API key `phc_…` |
| `POSTHOG_PERSONAL_API_KEY` | server `.env` | Personal key `phx_…`, `person:write`, MAYOS only |
| `POSTHOG_PROJECT_ID` | server `.env` | Numeric project id |
| `MAYOS_ENV` | server `.env` | `production` |
| `MAYOS_RELEASE_PHASE` | env | `closed_trial` now, `public` at launch |
| `POSTHOG_CLIENT_KEY` | release build define | Same `phc_…` key |

## 13. Litestream replication and restore on the production VPS (#372)

The production Compose stack runs one Litestream v0.5.21 process beside the
single API writer. Bind the same host data directory to `/data` read/write in
the API and Litestream containers, and mount
[`deploy/litestream.yml`](../deploy/litestream.yml) as Litestream's config. Set
`MAYOS_DATA_DIR=/data` and keep the deletion log at
`/data/deletions.db` (the default). The Litestream config reuses the API's R2
settings: `R2_ENDPOINT`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, and
`R2_SECRET_ACCESS_KEY`. Set `LITESTREAM_R2_PREFIX=litestream` in production;
the checked-in `.env.example` has a commented example. Litestream expands an
unset variable to an empty string, so the Compose environment must pass this
value explicitly; deletion and restore code default to `litestream` when it is
unset.
A changed `litestream.yml` takes effect on the next deploy, which restarts
Litestream automatically.
Deploy also recreates Litestream if its config mount source is missing or
unreadable.
Configure the production Compose API service with `MAYOS_LITESTREAM=true` only
while its Litestream replicator is running. Never enable this setting without
Litestream: the API then leaves automatic WAL checkpoints disabled.

Replica paths follow one mapping: prefix the SQLite path relative to `/data`.
The catalog is at `<prefix>/catalog.db/`, the deletion log at
`<prefix>/deletions.db/`, and the watched directory maps each ledger to
`<prefix>/users/<ledger-id>.db/`. Litestream's v0.5 directory watcher appends
the matched filename to its configured directory replica path. The deletion
replay removes the exact old ledger prefix, including all LTX objects.
Litestream may still upload a final sync for a ledger it held open when the
file was unlinked; the #377 rehearsal must delete a test Account and then list
`<prefix>/users/<ledger-id>.db/` a few minutes later to confirm it stays empty.

Only one Litestream process may replicate a given bucket and prefix at a time.
Do not run a second process against the same database paths and R2 prefixes:
Litestream v0.5 assigns local metadata and remote LTX state to each database
path. A rehearsal must use a separate prefix such as
`LITESTREAM_R2_PREFIX=rehearsal/litestream`, then delete that prefix after the
rehearsal. The #377 rehearsal must confirm that R2 contains the documented
per-database prefixes and complete one restore with this script before
production uses the config.

Deleting an Account removes its replica during the existing durable deletion
replay. An R2 failure leaves the deletion record pending, is logged, and the
startup/hourly replay retries it. This applies to the in-app endpoint and the
external deletion form because both call the same deletion service. Reused
usernames get a fresh ledger id (the new id includes part of the new immutable
account id); the old and new files therefore have different replica prefixes.
The restore script restores each exact ledger path and the full deletion replay
removes any restored prefix whose Account was deleted.

All three replica groups use a 1-hour `sync-interval`, so up to about one hour
of committed writes can be missing from R2 after a server failure. This is a
temporary cost-control policy until MAYOS has paying users. `watch: true`
remains enabled so a newly created ledger is picked up without a restart.
An unsynced workout remains on the phone as an offline draft and retries on
reconnect.
L1 compaction and L0-retention checking run daily; snapshot creation and
retention enforcement also run daily. No Litestream periodic R2 job is
configured more often than hourly.

Local WAL handling stays frequent while SQLite automatic checkpoints are
disabled for Litestream. Catalog and deletion databases are monitored each
second, and Player ledgers each 10 seconds. Litestream performs non-blocking
PASSIVE checkpoints every minute, also uses a separate 1,000-page checkpoint
threshold, and has an emergency TRUNCATE threshold of 121,359 pages (about
500 MB with 4 KB pages). These local monitor and checkpoint operations do not
call R2. The replica paths and deletion cleanup remain unchanged, so account
deletion still removes the exact ledger replica prefix.

The staging rehearsal measured idle CPU at 750 ledgers of 58.0% average /
118.6% maximum at a 1-second monitor interval, 23.1% / 59.2% at 10 seconds,
and 17.0% / 32.3% at 30 seconds. At 200-Player load, Litestream CPU was 28.2%,
20.1%, and 19.4%, respectively, with API throughput of 23.3, 24.8, and 22.9
requests/second. The 10-second ledger monitor remains to reduce idle CPU; it
does not set the R2 recovery window. At 1 second, earlier idle readings were
1.7% CPU and 27 MiB at 15 ledgers, then 13.8% and 184 MiB at 215 ledgers.

When paying users arrive, restore the previous R2 cadence by setting
`sync-interval: 1s` for `catalog.db` and `deletions.db`, `sync-interval: 10s`
for Player ledgers, and compaction levels to `30s`, `5m`, and `1h`. Restore
`l0-retention-check-interval: 15s` as well. Keep the local monitor and
checkpoint settings independent of the R2 cadence.

### Backup watcher (#616, ADR 099)

The `backup-watcher` container keeps Litestream's memory from growing with every
Player. It stops replicating the ledger of a Player not seen for 14 days, after
Litestream confirms a complete replica, and starts it again when the Player returns
or the ledger changes. Restoring does not change: an idle ledger's last replica is
its copy.

It is **off** by default. While off it stops nothing, and starts any ledger it finds
stopped. The API, `/readyz` and deploys do not depend on it.

**Before turning it on**

1. Litestream must be 0.5.20 or newer. With 0.5.18, a ledger that changed while
   stopped can start again without a new snapshot, so that change can be missing from
   its replica (fixed upstream in Litestream #1616). On an older version the watcher
   stops nothing and logs `Stopping no ledgers`. Check the running version:

   ```bash
   sudo docker exec "$(sudo docker ps -q --filter label=com.docker.compose.project=mayos \
     --filter label=com.docker.compose.service=litestream)" litestream version
   ```

2. Owner: in the Cloudflare dashboard, add a public hostname to the production tunnel
   (for example `backup-status.mayos.online`) that points to
   `http://backup-watcher:8080`.
3. Owner: in UptimeRobot, add a second HTTP monitor on that address, every 5 minutes,
   with the Discord alert contact.

**Turn on, off and check** (on the server)

```bash
compose() {
  sudo docker compose -f /opt/mayos/app/deploy/compose.server.yaml \
    --env-file /opt/mayos/.env --env-file /opt/mayos/app/deploy/.image.env -p mayos "$@"
}

# On: set MAYOS_BACKUP_WATCHER=on in /opt/mayos/.env, then:
compose up -d --no-deps backup-watcher

# Off: set MAYOS_BACKUP_WATCHER=off, then run the same command. Every stopped ledger
# starts again; "Started N ledger(s) again" is logged.

# Check
compose logs --since=30m backup-watcher
compose exec backup-watcher curl -sS http://localhost:8080/
compose exec litestream litestream list -socket /run/litestream/litestream.sock
```

After a server-pulled deploy (§14), use `/opt/mayos/src/deploy/compose.server.yaml`
in place of the `app` path.

The page answers `ok` (200), or `stale` (503) when no scan has completed for 2 minutes,
and nothing else. A scan does not complete while Litestream or the catalog cannot be
read, or a stopped ledger cannot be started.

If the watcher itself is broken, restart Litestream. It replicates every ledger after
a restart, whatever was stopped before:

```bash
compose stop backup-watcher
compose restart litestream
```

After turning it on, the owner stops the watcher once (`compose stop backup-watcher`),
confirms the Discord alert, then starts it (`compose up -d --no-deps backup-watcher`)
and confirms the recovery message. Then run the restore drill below with
`--check-players`.

A restarted watcher, including one replaced by a deploy, starts every ledger it finds
stopped, because it cannot know whether they changed meanwhile. It stops the idle ones
again from about an hour later.

### Litestream disaster restore

### Read-only restore drill (#586)

Run the drill on any Ubuntu host with Python 3.11+, the repository checkout,
its Python dependencies installed, and (for the R2 mode) the Litestream
v0.5.4+ binary. The target must be a new or empty scratch path outside the
live data directory and must not contain MAYOS databases. The drill does not
reapply deletions or start the API; it only restores files and checks them.

1. Stop before any live restore operation: this drill is for a scratch path.
   Pick a path such as `/var/tmp/mayos-restore-drill-$(date +%s)`.
2. In the checkout, create and activate a virtual environment and install the
   project requirements using the repository's normal setup instructions.
3. For an R2 replica drill, export the same four R2 settings used by
   Litestream, plus the production replica prefix:

   ```bash
   export R2_ENDPOINT='https://<account-id>.r2.cloudflarestorage.com'
   export R2_BUCKET='<bucket>'
   export R2_ACCESS_KEY_ID='<access-key>'
   export R2_SECRET_ACCESS_KEY='<secret-key>'
   export LITESTREAM_R2_PREFIX=litestream
   export MAYOS_DATA_DIR=/data
   python scripts/restore_drill.py "/var/tmp/mayos-restore-drill-$(date +%s)" --source r2
   ```

4. For the latest daily snapshot instead, point `--backups-dir` at the
   directory containing `daily/` and run:

   ```bash
   python scripts/restore_drill.py "/var/tmp/mayos-daily-drill-$(date +%s)" \
     --source daily --backups-dir /mnt/mayos-data/backups
   ```

   On the production server, `docker run --env-file /opt/mayos/.env` keeps the
   quotes that Compose strips; pass the R2 values unquoted. The 2026-11-30 run is
   recorded in `docs/design-review/377/restore-drill-2026-11-30.md`.

   To also check active and idle Players (ADR 099), add `--check-players` where
   `MAYOS_DATA_DIR` (or `--live-data-dir`) is the live data directory. It reads the
   live ledgers and compares their content with the restored ones. Every live ledger
   must have a restored copy, and an idle Player's must be identical. An active
   Player's may differ, because R2 is up to an hour behind. An idle ledger written in
   the last hour, before the watcher stopped it again, can also differ: repeat the
   drill later. It prints counts only.

5. Confirm every line reports `integrity_check=ok`, and record the printed
   database count, byte sizes and total duration. Keep the scratch copy only as
   long as needed, then remove that specifically named scratch directory.

R2 mode restores `catalog.db`, `deletions.db`, and every ledger replica.
Daily snapshots intentionally contain only the catalog and live ledgers:
`deletions.db` is kept outside snapshots so an older snapshot cannot reverse
account deletions (ADR 039/044). The daily drill reports that exclusion.

The command refuses the configured live data directory, any path inside it,
any destination that already contains MAYOS databases, and any non-empty
destination. It never invokes the production restore/replay path.

Run this while the API and Litestream writer are stopped. Use a maintenance
environment that has the project Python dependencies, the `litestream` v0.5.4+
binary, and the four R2 environment variables above. The destination may be a
new path or an existing empty directory; the script refuses a non-empty target
and stages all files before publishing the restored directory.

```bash
set -euo pipefail

export MAYOS_DATA_DIR=/data-restore
export MAYOS_DELETIONS_DB="$MAYOS_DATA_DIR/deletions.db"
export LITESTREAM_R2_PREFIX=litestream
python scripts/litestream_restore.py "$MAYOS_DATA_DIR"

# Reapply the current replicated deletion log before starting the API.
unset MAYOS_REQUIRE_PERSISTENT_DATA  # /data-restore is a staging directory, not the mounted volume.
python scripts/reapply_deletions.py \
  --catalog "$MAYOS_DATA_DIR/catalog.db" \
  --users-dir "$MAYOS_DATA_DIR/users" \
  --backups-dir "$MAYOS_DATA_DIR/backups"

sqlite3 "$MAYOS_DATA_DIR/catalog.db" 'PRAGMA integrity_check;'
sqlite3 "$MAYOS_DATA_DIR/deletions.db" 'PRAGMA integrity_check;'
for database in "$MAYOS_DATA_DIR"/users/*.db; do
  sqlite3 "$database" 'PRAGMA integrity_check;'
done
```

The script enumerates ledger replica directories from R2 and runs one
`litestream restore` command for the catalog, deletion log, and each ledger;
Litestream does not batch restore. It writes into a sibling staging directory
and publishes it only after every restore succeeds. If any command fails, the
staging directory is removed and the target stays empty. Keep
`deletions.db` with the restored catalog and run the full replay before serving
traffic so a pre-deletion catalog cannot recreate a deleted Account.

## 14. Production server deployment (#380)

The production API runs on one Contabo Cloud VPS in Germany (EU): 4 vCPU,
8 GB RAM, 100 GB SSD, one IPv4 address, on a monthly term. Application data
lives in `/mnt/mayos-data/data` on the server's local disk; Compose
bind-mounts it at `/data` in both the API and Litestream containers. The
long-syntax bind disables host-path creation, so the containers fail to start
if the bootstrap-created data directory is absent.

Durability rests on the local disk and Litestream replication to R2. All
replicas sync hourly, so up to about one hour of the newest committed writes
can be lost if the server dies; this temporary policy remains in effect until
MAYOS has paying users. Litestream still monitors catalog/deletion WALs each
second and Player-ledger WALs every 10 seconds, and checkpoints locally every
minute while automatic SQLite checkpoints are disabled. These local tasks do
not incur R2 operations. Daily R2 snapshots remain the second backup layer.
The server is ordered in Contabo's panel and prepared by the provider-neutral
`deploy/setup_vps.sh` bootstrap. Follow the
[server setup checklist](SERVER_SETUP.md#3-provision-the-server) for
provisioning, UFW and Docker port guidance, SSH hardening, secret migration,
first deployment, restore/copy rehearsal, and verification. Day-to-day API
operations are in §10.

The API image builds from the rsynced checkout with `Dockerfile.fly`. Deploy
access uses the root-only `/opt/mayos/.env` for Compose interpolation and runs
Docker commands through `sudo`; the `deploy` account is not in the Docker group.
The deploy script writes the required image tag to the deploy-owned
`/opt/mayos/app/deploy/.image.env` and supplies both env files to Compose.

### Normal release flow: `release-runner` (#1116)

Normal staging, production, rollback, and server test runs use
[`release-runner`](https://github.com/ahmedtvmer/release-runner), a separate
public CLI companion tool that drives MAYOS's existing `deploy/deploy_server.sh`
and `scripts/deploy_web.sh` scripts (see its `README.md` for setup and
`config.toml` options):

```bash
# Check production, staging, test lock/queue, disk space, and local log
release-runner status

# Queue quick checks on the test server (or backup full runs)
release-runner test run <commit> <test-file> --label <label> --owner <owner>
release-runner test run <commit> --full app --label <label> --owner <owner> --wait

# Run the Player check on the exact commit being staged or shipped
release-runner test run <sha> tests/test_player_check.py --label logic

# Deploy a green commit to staging (server + web), then record the owner's review
release-runner stage <commit> --label <label> --tickets <tickets>
release-runner stage --reviewed ok
release-runner stage --reviewed problem --note "<note>"

# Ship to production in two steps (preview, then owner approval for that exact commit)
release-runner ship <commit>
release-runner ship <commit> --approved "<approval>"
release-runner ship --resume

# Roll back production (preview first, then roll back with a reason)
release-runner rollback
release-runner rollback --reason "<reason>"
release-runner rollback --reason "<reason>" --server <commit> --web <commit>
```

**Production gate and rollback limits:**

- `release-runner ship` requires the full GitHub Actions run (`Production Image
  Smoke Test`, `Lint`, `Unit, Concurrency & Telemetry Tests`, and `Mobile Tests`
  on the commit or an ancestor with identical app code) to be green on that
  exact `origin/master` commit, a matching staging deploy, a kept web build for
  production's current web commit, and the owner's explicit approval. Server
  test queue runs never replace those GitHub Actions checks.
- **Player check (#1154):** `release-runner stage` and `release-runner ship`
  continue only when `tests/test_player_check.py` has passed on the server
  (`release-runner test run <sha> tests/test_player_check.py --label logic`)
  for the exact commit being staged or shipped. See
  [docs/agents/player-check.md](agents/player-check.md) for the rule that a fix
  for a reported logic bug adds a conversation.
- **Ledger schema guard:** `release-runner` cannot roll back to an older server
  image after a release that raised `CURRENT_LEDGER_SCHEMA_VERSION`. Both
  automatic post-deploy rollback and manual `release-runner rollback` refuse a
  target whose ledger schema is lower than production's current schema; fix
  forward instead.
- **Compose file across `pull` releases:** `deploy/deploy_server.sh pull`
  releases build from `/opt/mayos/src` and do not refresh `/opt/mayos/app`,
  which holds the server Compose file used at runtime. Check the Compose file
  under `/opt/mayos/app` before rolling back across a Compose change.

The manual `deploy/deploy_server.sh` steps in the subsections below stay
working as the **fallback when `release-runner` is broken or unavailable** (and
`scripts/deploy_web.sh` in §11 stays working as the manual web fallback).

### Deploy (#376)

> **Manual fallback.** Use `release-runner` above for normal releases; the
> manual `deploy/deploy_server.sh` commands below (Deploy, Rollback, Staging,
> and Server-pulled deploy) are the fallback when `release-runner` is broken or
> unavailable.

Run the deploy command from the main checkout, never from a linked git worktree.
It fetches `origin/master` and refuses unless HEAD equals that exact commit;
merge a branch through a PR before deploying it to production. `rollback` and
the server-side `pull` keep their existing commit rules.
Set `MAYOS_DEPLOY_HOST` in the owner machine's environment or the checkout's
ignored `.env` file:

```bash
export MAYOS_DEPLOY_HOST=YOUR_SERVER_IPV4
./deploy/deploy_server.sh
```

The command records the full commit and tags the server-built image with its
short commit SHA. If that tag already exists, it adds a UTC timestamp suffix so
it cannot replace a kept rollback image. It warns when the checkout has
uncommitted changes. `rsync --delete --delete-excluded` uploads the build
input to `/opt/mayos/app`, including `data/processed_exercises.csv` and
`data/exercise_curation.csv`, while excluding runtime data, local environments,
mobile outputs, caches, worktrees, and secrets. It never runs `git pull` on the
server.

Docker builds `api` on the server and reuses its layer cache. The script first
runs `compose up -d --no-deps api` and polls the API container's `/readyz` for
up to three minutes. After readiness succeeds, it also runs Compose for the
`cloudflared`, Litestream and `backup-watcher` services, applying any changed image
tags. A watcher that does not start prints a warning and does not fail the deploy. The
last three API image tags
are kept in `/opt/mayos/state/deploy-history.tsv`; older `mayos-api` images are
removed while the running image is retained. After a successful deploy, the
script also prunes Docker build cache older than 168 hours and prints `df -h /`;
it warns if less than 5 GB is free. Images are several GB each, so this cleanup
helps preserve space on the 100 GB disk.

If readiness fails, the script reads `CURRENT_LEDGER_SCHEMA_VERSION` from both
images. It automatically restores the previous image when its schema version
is at least the new image's version, then checks readiness again. If the new
version is higher, or either version cannot be read safely, it leaves the new
image running and explains that Training ledgers may have migrated.

`status` prints the current tag, the kept tags, and the `/readyz` response:

```bash
./deploy/deploy_server.sh status
```

### Cloudflare Tunnel image upgrade and rollback

The production connector image is pinned in `deploy/compose.server.yaml`.
Staging's API joins the production network and uses that same connector through
the `api-staging` alias; `deploy/compose.staging.yaml` does not run a second
tunnel connector.

To upgrade, change the connector to an exact release tag, merge the change to
`master`, and deploy it to staging first:

```bash
./deploy/deploy_server.sh staging up
```

Check staging readiness and the staging route at `https://staging.mayos.online`.
Staging validation exercises the API through the currently running production
connector; it does not start a separate tunnel image. After staging passes,
deploy the merged `master` checkout to production with the command in §14.
Once the API is ready, the production deploy recreates `cloudflared` with the
new pinned image. Keep `TUNNEL_TOKEN` and the Cloudflare tunnel configuration
unchanged.

To roll back the connector, restore its previous exact image tag in
`deploy/compose.server.yaml`, merge that change to `master`, then deploy the
merged checkout to production. The successful production deploy applies the
previous tag to `cloudflared`; the API image rollback command does not change
the connector tag.

### Rollback (#376)

Pass a full commit SHA or an unambiguous SHA prefix for one of the last three
kept images. The command restarts that image only when its ledger schema version
is at least the currently running image's version; otherwise the schema guard
refuses the rollback. It then checks `/readyz`:

```bash
./deploy/deploy_server.sh rollback COMMIT_SHA
```

### Staging (#672, ADR 101)

Use the same `MAYOS_DEPLOY_HOST` as production, from any checkout branch
(linked worktrees are allowed):

```bash
./deploy/deploy_server.sh staging up
./deploy/deploy_server.sh staging status
./deploy/deploy_server.sh staging down
```

`up` uploads this checkout to `/opt/mayos/state/staging`, builds on the server,
and waits up to three minutes for `/readyz`. It warns about uncommitted files,
which are included in the build. Staging uses its own `mayos-staging` Compose
project, `mayos-api-staging` images (last two kept), lock and history. It does
not change production containers, `/opt/mayos/app/deploy/.image.env`, production
history or rollback state. Its API and temporary BuildKit builder are each
capped at 1536 MB; its builder is removed after building, without pruning the
production build cache.
Protected data files missing from the checkout are taken from `/opt/mayos/inputs`.

`status` shows whether the API is running, its commit, container start time and
auto-stop deadline. `down` stops and removes only the staging API. A systemd
timer stops it at the first check after four hours (checks every 15 minutes).
Set a positive whole number `MAYOS_STAGING_TTL_HOURS` in `staging.env` before
`up` to change that lifetime; each new `up` restarts the clock. Container
restart is disabled. A failed readiness check leaves staging available for
inspection until `down` or the timer stops it.

Staging is at `https://staging.mayos.online`. Configure the existing Cloudflare
tunnel route for that hostname to `http://api-staging:8000`. The production
project is invoked with `-p mayos` and creates `mayos_default`; staging joins
that external network with the `api-staging` alias. When staging is off, the
hostname shows a tunnel error page. No new host port is published.

One-time server setup, run by the owner after merge (not by deploy):

```bash
sudo install -d -o root -g root -m 0755 /mnt/mayos-data/staging
if ! sudo test -e /opt/mayos/staging.env; then
  sudo install -o root -g root -m 0600 /dev/null /opt/mayos/staging.env
fi
sudoedit /opt/mayos/staging.env
```

Set independent
`JWT_SECRET` and `ANONYMOUS_ID_SECRET`, plus
`MAYOS_STAGING_HOSTNAME=staging.mayos.online` and any API settings needed for
the review, such as `LLM_API_KEY`. Do not copy production sign-in secrets.
Set `SENTRY_DSN` to the **mayos-api-staging** Sentry project's key (never the
production `mayos-api` key), so every staging start runs the same Sentry
start-up code as production (#843; a start-up crash that only happens with
Sentry configured reached production on 2026-11-23). Compose sets
`SENTRY_ENVIRONMENT=staging`.
The script refuses `up` with a missing settings file or data folder; create
them using the steps above. Preparing or copying the old staging data from
`/mnt/mayos-data/staging-data-202611081327` is a separate owner operation.

Compose fixes the staging environment, disables Litestream and Discord
alerts, and clears `SMTP_HOST` regardless of settings-file values. Emails
appear in `docker logs` instead of being sent:

```bash
sudo docker logs mayos-staging-api-staging-1
```

Install the auto-stop helper and units using the shared unit installation
steps below. Enable the timer before starting staging; no staging API is
started by enabling it. If the queue is already installed, run just the new
staging install lines, `daemon-reload` and the timer enable command.

### Server-pulled deploy (#590, ADR 098)

The server can fetch a public commit and deploy it without SSH or a GitHub
credential leaving the server. One-time setup on the server:

```bash
sudo install -d -o deploy -g deploy -m 0750 /opt/mayos/inputs
sudo install -d -o deploy -g deploy -m 0750 /opt/mayos/src
```

Copy `processed_exercises.csv`, `food_library.csv`, and `food_portions.csv`
once from the workstation into `/opt/mayos/inputs/`, owned by `deploy` and
readable only to the deploy account. Keep these licensed inputs out of Git.
They are copied only into the checked-out commit's `data/` build context. The
checkout is created automatically at `/opt/mayos/src` on the first pull. Docker
and the existing `/opt/mayos/.env`, state directory, Compose stack, and deploy
account setup remain prerequisites.

Run this on the server as `deploy`:

```bash
/opt/mayos/src/deploy/deploy_server.sh pull COMMIT_SHA
```

The command fetches `origin/master`, verifies that the exact requested commit
is reachable from it, and checks the two named GitHub Actions check runs on
that SHA through the unauthenticated public REST API. Both must be completed
successfully; if GitHub lists multiple attempts for a check name, only the
latest run is considered. The API request asks for up to 100 runs. Set
`MAYOS_REQUIRED_CHECKS` to a pipe-separated list to configure different exact
check-run names. A nonblocking lock at `/opt/mayos/state/deploy.lock` prevents
overlapping deploys. It refuses an unknown/non-master commit,
missing or non-green check, API error, or missing protected input before
building. The build runs locally on the server and uses the same readiness,
history, companion-service, schema guard and automatic rollback flow as the
workstation deploy. The workstation `deploy`, `rollback`, and `status`
commands remain available as before.

### Factory deploy queue (#607, ADR 098)

The factory bot can request a deploy without access to the `deploy` account,
Docker, sudo, or any other deploy files. The server runs the queue consumer as
`deploy`; it invokes the checked-out `deploy/deploy_server.sh pull <sha>` and
stores a bounded output tail with the result. The factory writes a request as
two UTF-8 text lines: a request id of 1–64 ASCII letters, digits, `_` or `-`,
then exactly one lowercase 40-character commit SHA. The filename must be
`<request-id>.request`. Invalid requests produce a refusal result and never
invoke the deploy script. Results are `<request-id>.result`, containing the
request id, commit, outcome and up to 20 trailing output lines.

A checkout cloned before the repository was renamed still points at the old
address, and the deploy refuses it. Update it once:

```bash
sudo -u deploy git -C /opt/mayos/src remote set-url origin https://github.com/ahmedtvmer/MAYOS.git
```

Install once as the owner (the `factory` group and user must already exist):

```bash
sudo install -d -o deploy -g factory -m 2770 /opt/mayos/deploy-queue/requests
sudo install -d -o deploy -g factory -m 2750 /opt/mayos/deploy-queue/results
sudo -u deploy git clone https://github.com/ahmedtvmer/MAYOS.git /opt/mayos/src
sudo install -D -o root -g root -m 0755 deploy/deploy_queue_runner.sh /usr/local/libexec/mayos/deploy_queue_runner.sh
sudo install -D -o root -g root -m 0644 deploy/staging_server.bash /usr/local/libexec/mayos/staging_server.bash
sudo install -o root -g root -m 0644 deploy/systemd/mayos-deploy-queue.path /etc/systemd/system/
sudo install -o root -g root -m 0644 deploy/systemd/mayos-deploy-queue.service /etc/systemd/system/
sudo install -o root -g root -m 0644 deploy/systemd/mayos-staging-autostop.timer /etc/systemd/system/
sudo install -o root -g root -m 0644 deploy/systemd/mayos-staging-autostop.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now mayos-deploy-queue.path
sudo systemctl enable --now mayos-staging-autostop.timer
```

Clone the checkout before enabling the path unit: it supplies the pull script
the queue runner invokes, and does not exist until the first clone. The runner
itself lives under `/usr/local/libexec`, outside the checkout that pull updates,
and is changed only by the owner. The same holds for the staging TTL copy of
`staging_server.bash`: deploys never update it, so `staging up` and
`staging status` warn when it differs from the deployed script and print the
`sudo install` command that refreshes it. Rerun that command whenever the
warning appears; a stale copy can silently never stop staging. The pull script uses `sudo docker` as required
by ADR 072 and #590, so the service allows setuid and keeps `/usr` and `/etc`
protected while leaving the deployment tree writable.

The setgid request directory creates files in the `factory` group; the factory
can create requests there but cannot list or read deploy-owned files elsewhere.
The results directory grants the group read and traversal only. The service
serializes processing, runs one request per activation as `deploy`, and writes
the refusal as a result. Once a result is written, the service exits successfully
for every outcome so repeated refusals cannot exhaust systemd's start limit.
Point
`MAYOS_DEPLOY_SCRIPT` in the service if the checkout path differs from
`/opt/mayos/src/deploy/deploy_server.sh`; update the unit's `ExecStart` and
queue environment paths if the installation root differs.
