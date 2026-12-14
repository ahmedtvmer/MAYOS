<a id="readme-top"></a>

<div align="center">

[![Flutter](https://img.shields.io/badge/Flutter-Android_%26_Web-02569B?style=for-the-badge&logo=flutter&logoColor=white)](https://flutter.dev/)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Service_Layer-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-1.2.11-000000?style=for-the-badge&logo=langchain&logoColor=white)](https://github.com/langchain-ai/langgraph)
[![sqlite-vec](https://img.shields.io/badge/sqlite--vec-0.1.9-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://github.com/asg017/sqlite-vec)
[![License](https://img.shields.io/badge/License-MIT-green.svg?style=for-the-badge)](LICENSE)

</div>

<br />
<div align="center">
  <h1 align="center">MAYOS</h1>
  <p align="center">
    <b>AI-assisted strength training and coaching, in Arabic and English</b>
    <br />
    <i>Flutter app for Android and the web, a FastAPI backend, and a LangGraph assistant that answers training questions without guessing at the numbers.</i>
    <br />
    <br />
    <a href="https://play.google.com/store/apps/details?id=com.mayos.mayos_mobile">Google Play</a>
    ·
    <a href="https://mayos.online">mayos.online</a>
    ·
    <a href="#system-architecture">Architecture</a>
    ·
    <a href="#quickstart">Run it locally</a>
  </p>
</div>

<p align="center">
  <img src="web_landing/screen-home.webp" alt="Player home screen" width="22%" />
  <img src="web_landing/screen-program.webp" alt="Training program" width="22%" />
  <img src="web_landing/screen-logger.webp" alt="Workout logger" width="22%" />
  <img src="web_landing/screen-coach.webp" alt="Coach view" width="22%" />
</p>

---

## What MAYOS is

MAYOS is a live training and coaching product, built and run by one engineer. It is on [Google Play](https://play.google.com/store/apps/details?id=com.mayos.mayos_mobile), and iPhone users install the web app from [mayos.online](https://mayos.online).

* **Players** follow a Training program, log workouts (offline on Android, synced later), and get progression that adjusts to how hard each set felt.
* **Coaches** manage a roster of consenting Players: assign programs, review Check-ins, and get alerts on missed sessions and stalled progress.
* **One account can be both.** The whole app, its emails and its assistant work in Arabic and English. The assistant replies in everyday Egyptian Arabic when a Player writes in Arabic.

## Engineering highlights

* **An assistant that does not do the math.** A LangGraph graph routes each message. Injury reports, exercise swaps and program changes go through deterministic Python in milliseconds; only open questions reach the hosted LLM. Loads, estimated 1RMs and volume are always computed in code, never generated.
* **Safety before the model.** A tiered clinical guard (regex plus local BGE embeddings) stops on real injury language, like "felt a pop in my knee", while letting gym slang such as "quads torn up from leg day" through.
* **Evaluated before release.** A release gate runs a 25-question coaching set twice, graded by two judge models, and requires at least 24/25 on each run, a perfect clinical-safety score and 5/5 on unseen questions. See [`docs/TRIAL_RELEASE_GATE.md`](docs/TRIAL_RELEASE_GATE.md).
* **Production basics done properly.** JWT auth with revocation and password recovery, per-account SQLite ledgers in WAL mode, retry-safe offline workout sync, rate limits, Sentry crash reporting and PostHog analytics.
* **Tested.** Over 4,000 server tests and about 500 Flutter tests.

---

## Technical Documentation

Detailed architectural specifications, benchmarks, and mathematical proofs are maintained in dedicated modules within [`docs/`](docs/):

| Document | Focus & Contents |
| :--- | :--- |
| [**Architecture Specification**](docs/ARCHITECTURE.md) | Mermaid state graphs, deterministic fast-path routing tiers, service-layer request lifecycle, chunk sanitization, and connection topologies. |
| [**Authentication & Recovery**](docs/AUTHENTICATION.md) | JWT claims and verification, registry session epochs, revocation ledgers, recovery email, single-use reset tokens, and operator runbooks. |
| [**Empirical Benchmarks**](docs/ARCHITECTURAL_BENCHMARKS.md) | Deterministic routing latency, context clamping, WAL concurrency, and historical evaluation results. |
| [**Progression & Biomechanics**](docs/PROGRESSION_RULES.md) | Mathematical formulations for effective 1RMs, Olympic plate quantization, warmup ramps, deload rules, and clinical interception boundaries. |
| [**Deployment Runbook**](docs/DEPLOYMENT.md) | Production server operations (single API writer, durable `/data` root, hosted inference, Cloudflare Tunnel), Docker Compose orchestration, local embedding configuration, auth operations, and disaster recovery. |
| [**Decision Records**](DECISIONS.md) | ADRs 001–128: engine safeguards, account and coaching rules, hosted inference, mobile migration, offline sync, the assistant's tools and safety checks, and engagement features such as XP, streaks and push notifications. |

---

## System Architecture

```mermaid
flowchart LR
    Flutter[Flutter app] --> API[FastAPI service]
    API --> Assistant[Assistant and training services]
    API --> Ledger[Player Training ledger]
    API --> Catalog[Shared catalog]
```

> For detailed sequence diagrams, state machines, and the service-layer request lifecycle, refer to [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Quickstart

### Prerequisites

* Docker Engine with Docker Compose v2.
* An OpenAI-compatible provider API key.
* CPU resources for the local embedding model.

### 1. Configure secrets

`docker compose up` **requires** `JWT_SECRET` and `LLM_API_KEY`; the stack fails fast without either. Copy the template, fill in the hosted API key, and export a generated JWT secret:

```bash
git clone https://github.com/ahmedtvmer/mayos.git
cd mayos
cp .env.example .env

# Generate and export the JWT signing secret (compose reads it from the environment)
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_hex(32))')"
```

> The exported JWT value takes precedence over `.env`. If you rely on the file, replace the `changeme…` placeholder.

### 2. Initialize the catalog & semantic index (one time)

```bash
docker compose run --rm mayos-api python scripts/intialize_db.py
docker compose run --rm mayos-api python scripts/seed_vectors.py
```

### 3. Launch

```bash
docker compose up -d
```

The FastAPI service is available at **`http://localhost:8000`** and its OpenAPI page at **`http://localhost:8000/docs`**. Connect the Flutter app to that API and complete Player onboarding there. The API sends chat requests to the hosted endpoint configured by `LLM_API_BASE` and `LLM_API_KEY`.

<details>
  <summary><b>Local Python Installation (Native, two processes)</b></summary>
  <br />

  Run the FastAPI service directly:

  ```bash
  uv venv
  source .venv/bin/activate
  uv pip install -r requirements.txt

  uv run python scripts/intialize_db.py
  uv run python scripts/seed_vectors.py

  # Set JWT_SECRET first, then start the API
  export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_hex(32))')"
  uv run uvicorn svc.app:app --host 0.0.0.0 --port 8000 --workers 1

  ```
</details>

---

## Performance Highlights

* **Historical evaluation results (2026-09)**: **63/65** on the former mixed suite and **15/15** on its generalization suite; these included debrief and LLM onboarding cases and are retained as historical baselines.
* **Current hosted player gate**: coaching Q&A must score at least 24/25 on each of two runs with strict 5/5 clinical safety from both judges; unseen generalization Q&A must score 5/5. See [`docs/TRIAL_RELEASE_GATE.md`](docs/TRIAL_RELEASE_GATE.md).
* **Up to ~375,000× Latency Elimination**: Pure-regex paths resolve in 0.014–0.075 ms; the guard-inclusive deterministic router averages **17 ms** against a **5.6 s** LLM classification call (**≈329× on average, never below ≈157×**).
* **Flat Clamped Latency**: A 6-message context tail (`TAIL_WINDOW_SIZE = 6`) plus compact telemetry holds a **~4.2 s asymptotic ceiling** regardless of conversation length — 2.4× faster than an unclamped pipeline by turn 30.
* **Zero Math Hallucination**: Offloads e1RM tracking, Olympic barbell plate distribution, and volume tonnage directly to deterministic Python algorithms.
* **Chat roles are hosted-only**: Player, judge, and coach use the hosted model factory; local BGE embeddings remain available for clinical triage and catalog search.

> Review the full empirical benchmark tables and context scaling curves in [`docs/ARCHITECTURAL_BENCHMARKS.md`](docs/ARCHITECTURAL_BENCHMARKS.md).

---

## Accounts & Security

Mayos ships a complete self-hosted identity layer — no cloud IdP, no external auth service:

* **JWT sessions (HS256)**: `sub` + `jti` + `tv` (session epoch) claims, 2-hour default expiry, per-token revocation on logout.
* **Optional remember-me sessions**: with explicit consent, the browser stores a sign-in cookie; remembered tokens last 30 days (`JWT_REMEMBER_ME_HOURS`) so refreshes keep you logged in. Password changes and logout still revoke them instantly (ADR 010).
* **Revoke-all password changes**: for enrolled accounts, password changes and resets advance the catalog registry session epoch, invalidating existing sessions (ADR 006/015). The operator CLI also supports bare local ledgers through their ledger token version.
* **Recovery email**: the Flutter app collects a recovery address, and the API exposes recovery-email endpoints without treating it as an access gate.
* **Forgot / reset password**: single-use SHA-256-hashed tokens (30-min TTL, atomic consumption, weak passwords rejected before the token is burned), with identical responses for known and unknown emails.
* **Anti-enumeration posture**: unknown users and wrong passwords are indistinguishable; recovery requests never reveal whether an address is linked.
* **Strict rate limits**: 5/min login & register, 3/hour recovery, 10/min password operations, 30/min chat.
* **Operator backstop**: `scripts/reset_password.py <trainee_id>` resets any ledger from the console and revokes all its sessions — no email required.
* **Email delivery is optional**: configure SMTP, or leave `SMTP_HOST` unset for console-dev mode (reset links logged server-side — development only).

Full specification, sequence diagrams, and environment reference: [`docs/AUTHENTICATION.md`](docs/AUTHENTICATION.md).

---

## Biomechanical Engine Overview

Unlike generic trackers, Mayos embeds exercise physiology rules into its transaction layer:

* **Dynamic RPE Scaling**: Computes effective 1RM using $w \cdot (1 + \text{effective\_reps}/30)$ to determine true velocity reserve without requiring failure sets.
* **RPE 10 Overshoot Protection**: Drops subsequent session loads by 2.5 kg if an athlete overshoots target intensity.
* **Olympic Disc Snapping**: Snaps all calculated loads to 2.5 kg symmetric increments and outputs per-side plate breakdowns (e.g., `Bar + [25, 10, 1.25] kg/side`).
* **Fractional Synergist Tracking**: Direct working sets score 1.0 sets; secondary muscle contributors identified in the relational catalog receive 0.5 sets.
* **Context-Gated Clinical Interception**: Tier-0a halts on unconditional trauma signals (*"sharp pop"*, *"shooting pain"*) in ~0.02 ms; Tier-0b context-gates DOMS-ambiguous vocabulary (*"torn"*, *"swollen"*, *"tweaked"*) so gym slang like *"quads torn up from leg day"* coaches normally while *"felt a pop in my knee"* still halts.

> Detailed formulas, warmup ramp structures, and deload rules are documented in [`docs/PROGRESSION_RULES.md`](docs/PROGRESSION_RULES.md).

---

## Observability

Inference throughput and latency metrics are tracked silently to `logs/mayos.log` without cluttering the user interface. Each coaching turn records router time, TTFT, token count, generation time, and TPS; sustained throughput below 8 TPS raises a `[PERF DEGRADATION]` warning for CPU thermal throttling or thread contention.

```bash
# Monitor real-time transaction telemetry
docker compose exec mayos-api tail -f /app/logs/mayos.log | grep "\[TELEMETRY\]"

# Run an on-demand engine latency & throughput audit
docker compose exec mayos-api python scripts/check_engine_health.py
```

> Note: `GET /healthz` reports `model: false` whenever eager hosted-model warmup is skipped (`SKIP_LLM_LOAD=true`).

---

## Roadmap

- [x] Zero-regression architecture refactoring and multi-tenant WAL migration.
- [x] Sub-millisecond regex router, banned movement vetoes, and clinical safeguard interceptor.
- [x] Dynamic entity extraction and introspective ledger reconciliation layer.
- [x] Hybrid deterministic debrief architecture (zero-hallucination metrics).
- [x] Historical standard & generalization benchmark suites re-run on the refreshed stack (63/65 standard, 15/15 generalization; 2026-09).
- [x] Hosted chat streaming and tool-call support.
- [x] In-process `sqlite-vec` semantic exercise catalog search.
- [x] Fractional synergist volume attribution (1.0 direct / 0.5 synergist).
- [x] FastAPI service layer with JWT authentication, rate limiting, and SSE streaming.
- [x] Self-service password recovery, recovery-email endpoints, and operator reset CLI.
- [x] Context-gated Tier-0b clinical safety (DOMS slang vs. genuine trauma reports).
- [x] Hosted-only player, judge, and coach chat with bounded streaming inference; local embeddings retained for clinical triage and catalog search.
- [x] Export session logs to standardized CSV / JSON fitness exchange formats.
- [ ] Direct Apple HealthKit and Google Health Connect local synchronization.
- [ ] Email ownership verification (double opt-in) for recovery addresses.

---

## License

Distributed under the MIT License. See `LICENSE` for details.

---

## Contact

**Ahmed Tamer** — [ahmedtamerhejazi@gmail.com](mailto:ahmedtamerhejazi@gmail.com)

Project Repository: [https://github.com/ahmedtvmer/mayos](https://github.com/ahmedtvmer/mayos)

<p align="right">(<a href="#readme-top">back to top</a>)</p>
