#!/usr/bin/env bash
# v2.8 (LUMI-240) — the compose files resolve for both instances with a tag, and refuse to resolve without one
# (a hand-run `up` never silently takes another image). A throwaway instance dir stands in for ~/lumi/<instance>.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
touch "$tmp/settings.yaml" "$tmp/secrets.yaml" "$tmp/.env.migrated"  # v2.9: the mounted files
mkdir "$tmp/authored"  # v5.6: her authored texts' own copies
for instance in prod dev; do
  args=(--env-file "$here/deploy/compose/$instance.env" -f "$here/deploy/compose/compose.yaml")
  LUMI_INSTANCE_DIR="$tmp" LUMI_IMAGE_TAG=check docker compose "${args[@]}" config -q
  if LUMI_INSTANCE_DIR="$tmp" docker compose "${args[@]}" config -q 2>/dev/null; then
    echo "compose: $instance resolved without an image tag — it must not" >&2
    exit 1
  fi
  echo "compose: $instance resolves with a tag, refuses without one"
done
# v2.10 (LUMI-257) — the admin panel's project: resolves with a tag, refuses without one
admin=(--env-file "$here/deploy/admin/admin.env" -f "$here/deploy/admin/compose.yaml")
mkdir -p "$tmp/prod/data" "$tmp/dev/data" "$tmp/admin" "$tmp/deploy" && touch "$tmp/deploy/agent.lock"
LUMI_HOME_DIR="$tmp" LUMI_IMAGE_TAG=check docker compose "${admin[@]}" config -q
if LUMI_HOME_DIR="$tmp" docker compose "${admin[@]}" config -q 2>/dev/null; then
  echo "compose: admin resolved without an image tag — it must not" >&2
  exit 1
fi
echo "compose: admin resolves with a tag, refuses without one"
