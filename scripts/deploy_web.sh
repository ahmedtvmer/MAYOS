#!/usr/bin/env bash
# Build the Flutter web app in release mode and upload it to Cloudflare Pages
# (direct upload; issues #129/#130, ADR 048). No credentials live in the repo:
# they come from your environment or from a private env file outside it
# (see docs/CLOUDFLARE_PAGES_SETUP.md and docs/DEPLOYMENT.md section 11).
#
#   scripts/deploy_web.sh                     # production deploy
#   scripts/deploy_web.sh --preview           # deploy to a preview URL, production untouched
#   scripts/deploy_web.sh --redeploy <commit> # republish a kept build without rebuilding
#
# Env file: MAYOS_WEB_ENV (default ~/.config/mayos/web.env) is sourced when it
# exists; variables already set in the shell take precedence. It holds:
#   CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID   (wrangler auth; optional when
#                                                 `npx wrangler login` is active)
#   GOOGLE_WEB_CLIENT_ID                          (Google sign-in button)
#   POSTHOG_CLIENT_KEY                            (public PostHog project key)
# Checks (#439): the build must contain every startup file before upload;
# production first goes to a "preflight" preview that is checked live (real
# files, correct types, a real 404 for a missing asset, the security headers),
# and only then to main, which is checked the same way.
#
# Optional env: PAGES_PROJECT (default mayos), MAYOS_API_BASE_URL
# (default https://api.mayos.online; production builds allow only this address;
# staging/preview builds write the chosen address into the build output's
# _headers without editing mobile/web/_headers), PAGES_BRANCH (default main).
set -euo pipefail

env_file="${MAYOS_WEB_ENV:-$HOME/.config/mayos/web.env}"
if [[ -f "$env_file" ]]; then
  # Shell values win over the file, so one-off overrides still work.
  saved="$(export -p)"
  set -a
  # shellcheck disable=SC1090
  source "$env_file"
  set +a
  eval "$saved"
fi

cd "$(dirname "$0")/../mobile"

production_api_url="https://api.mayos.online"
project="${PAGES_PROJECT:-mayos}"
api_url="${MAYOS_API_BASE_URL:-$production_api_url}"
branch="${PAGES_BRANCH:-main}"
redeploy_commit=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --preview)
      branch="preview"
      shift
      ;;
    --redeploy)
      if [[ $# -lt 2 || -z "${2:-}" ]]; then
        echo "error: --redeploy requires a commit argument." >&2
        exit 1
      fi
      redeploy_commit="$2"
      shift 2
      ;;
    *)
      echo "error: unknown argument: $1" >&2
      echo "usage: deploy_web.sh [--preview] [--redeploy <commit>]" >&2
      exit 2
      ;;
  esac
done

if [[ -n "$redeploy_commit" ]]; then
  if [[ "$redeploy_commit" == "." || "$redeploy_commit" == ".." || ! "$redeploy_commit" =~ ^[A-Za-z0-9._-]+$ ]]; then
    echo "error: invalid commit for --redeploy: $redeploy_commit" >&2
    exit 1
  fi
  pages_output="build/releases/$branch/$redeploy_commit"
  check_build_dir="$pages_output/app"
  if [[ ! -d "$pages_output" || ! -d "$check_build_dir" ]]; then
    python3 - "build/releases" "$branch" "$redeploy_commit" <<'PY'
import sys
from pathlib import Path

releases_root = Path(sys.argv[1])
branch = sys.argv[2]
commit = sys.argv[3]

other_targets = sorted(
    target.name
    for target in (releases_root.iterdir() if releases_root.is_dir() else ())
    if target.is_dir() and target.name != branch and (target / commit / "app").is_dir()
)
if other_targets:
    targets_list = ", ".join(other_targets)
    print(
        f"error: no kept build for commit '{commit}' on target '{branch}' in "
        f"mobile/build/releases/{branch}/ (available on: {targets_list}).",
        file=sys.stderr,
    )
else:
    print(
        f"error: no kept build for commit '{commit}' on target '{branch}' in "
        f"mobile/build/releases/{branch}/.",
        file=sys.stderr,
    )
PY
    exit 1
  fi
  if [[ "$branch" == "main" ]]; then
    python3 - "$check_build_dir/build.json" "$production_api_url" <<'PY'
import json, sys
from pathlib import Path

build_json_path = Path(sys.argv[1])
expected_api = sys.argv[2].rstrip("/")
if not build_json_path.is_file():
    print(f"error: kept build is missing {build_json_path}; refusing production redeploy.", file=sys.stderr)
    raise SystemExit(1)
data = json.loads(build_json_path.read_text(encoding="utf-8"))
actual_api = str(data.get("api_base_url", "")).rstrip("/")
if actual_api != expected_api:
    print(
        f"error: kept build targets {actual_api!r}, not {expected_api!r}; refusing production redeploy.",
        file=sys.stderr,
    )
    raise SystemExit(1)
PY
  fi
else
  if [[ "$branch" == "main" && "${api_url%/}" != "$production_api_url" ]]; then
    echo "error: production builds (PAGES_BRANCH=main) only allow $production_api_url, got $api_url" >&2
    exit 1
  fi
fi

if [[ -z "${CLOUDFLARE_API_TOKEN:-}" ]] && ! npx --yes wrangler@latest whoami >/dev/null 2>&1; then
  echo "error: set CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID (Cloudflare Pages: Edit) or run 'npx wrangler login'." >&2
  exit 1
fi

git_commit=""
if [[ -z "$redeploy_commit" ]]; then
  if [[ "$branch" == "main" ]]; then
    for name in GOOGLE_WEB_CLIENT_ID POSTHOG_CLIENT_KEY; do
      if [[ -z "${!name:-}" ]]; then
        echo "warning: $name is unset; this production build ships without it." >&2
      fi
    done
  fi

  defines=(--dart-define="MAYOS_API_BASE_URL=$api_url")
  [[ -n "${GOOGLE_WEB_CLIENT_ID:-}" ]] && defines+=(--dart-define="GOOGLE_WEB_CLIENT_ID=$GOOGLE_WEB_CLIENT_ID")
  [[ -n "${POSTHOG_CLIENT_KEY:-}" ]] && defines+=(--dart-define="POSTHOG_CLIENT_KEY=$POSTHOG_CLIENT_KEY")

  # Build from an empty output folder, so files left by an earlier or concurrent
  # build can never mix with this one (#439).
  rm -rf build/web build/pages

  # Self-hosted CanvasKit and Workbox's scoped worker keep the CSP strict and reloads predictable.
  flutter build web --release --base-href /app/ --no-web-resources-cdn --pwa-strategy=none "${defines[@]}"

  # Workbox owns the app worker; Flutter's deprecated worker remains disabled.
  cp web/offline.html build/web/offline.html
  cp web/offline.js build/web/offline.js
  npx --yes workbox-cli@7.3.0 generateSW web/workbox-config.cjs

  # Record build metadata next to version.json for live release checks (#1111).
  git_commit="$(git rev-parse HEAD)"
  git_dirty="false"
  if [[ -n "$(git status --porcelain)" ]]; then
    git_dirty="true"
  fi
  python3 - "$git_commit" "$git_dirty" "$api_url" build/web/build.json <<'PY'
import json, sys
from datetime import UTC, datetime
from pathlib import Path

commit, dirty, api_base_url, target = sys.argv[1:]
payload = {
    "commit": commit,
    "dirty": dirty == "true",
    "api_base_url": api_base_url,
    "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
}
Path(target).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
PY

  # Refuse to upload a build that is missing a file the app needs to start.
  python3 ../scripts/check_web_build.py local build/web

  pages_output="build/pages"
  check_build_dir="build/web"
  PAGES_BRANCH="$branch" \
  MAYOS_API_BASE_URL="$api_url" \
  POSTHOG_CLIENT_KEY="${POSTHOG_CLIENT_KEY:-}" \
    python3 ../scripts/assemble_web.py build/web ../web_landing "$pages_output"

  if [[ ! -f "$pages_output/_headers" ]] || ! grep -qF "${api_url%/}" "$pages_output/_headers"; then
    echo "error: ${api_url%/} is not in $pages_output/_headers; the CSP would block the API." >&2
    exit 1
  fi
fi

# Upload to one Pages branch and check the deployment it created. Exits
# non-zero when the upload or the live check fails.
deploy_and_check() {
  local target="$1" log url
  log="$(mktemp)"
  npx --yes wrangler@latest pages deploy "$pages_output" \
    --project-name "$project" --branch "$target" --commit-dirty=true | tee "$log"
  url="$(grep -oE "https://[0-9a-f]+\.${project}\.pages\.dev" "$log" | head -n 1 || true)"
  rm -f "$log"
  if [[ -z "$url" ]]; then
    echo "error: could not find the deployment URL in the wrangler output." >&2
    return 1
  fi
  python3 ../scripts/check_web_build.py live "$url" "$check_build_dir"
}

if [[ "$branch" == "main" ]]; then
  # Production: check the same files on a preview first, so a broken build never
  # reaches mayos.online. Pages reuses the uploaded files, so the second upload is quick.
  if ! deploy_and_check preflight; then
    echo "error: the preflight deployment failed its checks; production was not touched." >&2
    exit 1
  fi
fi

if ! deploy_and_check "$branch"; then
  echo "error: the $branch deployment failed its checks." >&2
  if [[ "$branch" == "main" ]]; then
    echo "Roll back to the previous production deployment:" >&2
    echo "  Cloudflare dashboard > Workers & Pages > $project > Deployments > previous Production deployment > ... > Rollback to this deployment" >&2
    echo "  (list them: npx wrangler pages deployment list --project-name $project --environment production)" >&2
  fi
  exit 1
fi

if [[ -z "$redeploy_commit" ]]; then
  # Keep the newest three final Pages outputs per target branch for quick rollback (#1111).
  python3 - "$pages_output" "build/releases/$branch" "$git_commit" <<'PY'
import os, shutil, sys
from pathlib import Path

source = Path(sys.argv[1])
releases_root = Path(sys.argv[2])
commit = sys.argv[3]

releases_root.mkdir(parents=True, exist_ok=True)
destination = releases_root / commit
if destination.exists():
    shutil.rmtree(destination)
shutil.copytree(source, destination)
os.utime(destination, None)

releases = [entry for entry in releases_root.iterdir() if entry.is_dir()]
releases.sort(key=lambda entry: (entry.stat().st_mtime_ns, entry.name), reverse=True)
for stale in releases[3:]:
    shutil.rmtree(stale)
PY
fi

echo "Web deploy to $branch passed its live checks."
