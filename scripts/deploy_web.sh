#!/usr/bin/env bash
# Build the Flutter web app in release mode and upload it to Cloudflare Pages
# (direct upload; issues #129/#130, ADR 048). No credentials live in the repo:
# they come from your environment or from a private env file outside it
# (see docs/CLOUDFLARE_PAGES_SETUP.md and docs/DEPLOYMENT.md section 11).
#
#   scripts/deploy_web.sh            # production deploy
#   scripts/deploy_web.sh --preview  # deploy to a preview URL, production untouched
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
# (default https://api.mayos.online; must match the CSP connect-src in
# mobile/web/_headers), PAGES_BRANCH (default main).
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

if [[ -z "${CLOUDFLARE_API_TOKEN:-}" ]] && ! npx --yes wrangler@latest whoami >/dev/null 2>&1; then
  echo "error: set CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID (Cloudflare Pages: Edit) or run 'npx wrangler login'." >&2
  exit 1
fi
project="${PAGES_PROJECT:-mayos}"
api_url="${MAYOS_API_BASE_URL:-https://api.mayos.online}"
branch="${PAGES_BRANCH:-main}"
[[ "${1:-}" == "--preview" ]] && branch="preview"

if [[ "$branch" == "main" ]]; then
  for name in GOOGLE_WEB_CLIENT_ID POSTHOG_CLIENT_KEY; do
    if [[ -z "${!name:-}" ]]; then
      echo "warning: $name is unset; this production build ships without it." >&2
    fi
  done
fi

if ! grep -qF "$api_url" web/_headers; then
  echo "error: $api_url is not in mobile/web/_headers; the CSP would block the API." >&2
  exit 1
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

# Refuse to upload a build that is missing a file the app needs to start.
python3 ../scripts/check_web_build.py local build/web

pages_output="build/pages"
MAYOS_API_BASE_URL="$api_url" \
POSTHOG_CLIENT_KEY="${POSTHOG_CLIENT_KEY:-}" \
  python3 ../scripts/assemble_web.py build/web ../web_landing "$pages_output"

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
  python3 ../scripts/check_web_build.py live "$url" build/web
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
echo "Web deploy to $branch passed its live checks."
