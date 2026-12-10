#!/usr/bin/env bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
checkout=${1:?pass a new destination directory for the patched TensorFold tree}
[[ ! -e "$checkout" ]] || { echo "destination already exists: $checkout" >&2; exit 2; }
source "$repo/config/pins.env.example"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
fetch() {
  local url=$1 ref=$2 directory=$3
  git init -q "$directory"
  git -C "$directory" fetch -q --depth 1 "$url" "$ref"
  git -C "$directory" checkout -q --detach FETCH_HEAD
  test "$(git -C "$directory" rev-parse HEAD)" = "$ref"
}
fetch "$TENSORFOLD_REPO" "$TENSORFOLD_REF" "$checkout"
fetch "$MIAAI_REPO" "$MIAAI_SOURCE_REF" "$work/miaai"
for patch in "$work"/miaai/zig/patches/*.patch "$repo/patches/tensorfold-lab.patch"; do
  git -C "$checkout" apply --check "$patch"
  git -C "$checkout" apply "$patch"
done
printf 'Prepared %s\n' "$checkout"
