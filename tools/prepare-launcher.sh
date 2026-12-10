#!/usr/bin/env bash
# Recreate the launcher shared by the two benchmark arms.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
source "$repo/config/pins.env.example"
checkout=${1:?pass a new directory for the launcher}
[[ ! -e "$checkout" ]] || { echo "destination already exists: $checkout" >&2; exit 2; }
git init -q "$checkout"
git -C "$checkout" fetch -q --depth=1 "$MIAAI_REPO" "$MIAAI_BASELINE_REF"
git -C "$checkout" checkout -q --detach FETCH_HEAD
test "$(git -C "$checkout" rev-parse HEAD)" = "$MIAAI_BASELINE_REF"
git -C "$checkout" apply --check "$repo/patches/miaai-site-launcher.patch"
git -C "$checkout" apply "$repo/patches/miaai-site-launcher.patch"
printf 'Prepared %s. Copy scripts/local.sh.example to scripts/local.sh and set your four-node topology.\n' "$checkout"
