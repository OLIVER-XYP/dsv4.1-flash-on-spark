#!/usr/bin/env bash
# AgentX 1.0.14 resolves this dataset through the default ref. Use a dedicated cache.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
source "$repo/config/pins.env.example"
cache=${1:?pass a dedicated Hugging Face Hub cache directory}
mkdir -p "$cache"
cache=$(cd "$cache" && pwd)
layout="$cache/datasets--semianalysisai--cc-traces-weka-062126-256k"
if [[ -e "$layout/refs/main" ]] && [[ $(cat "$layout/refs/main") != "$AGENTX_DATASET_REVISION" ]]; then
    printf 'Use a dedicated cache with no conflicting refs/main.\n' >&2
    exit 1
fi
hf download "$AGENTX_WEKA_256K_REPO" --repo-type dataset --cache-dir "$cache" --revision "$AGENTX_DATASET_REVISION"
test -d "$layout/snapshots/$AGENTX_DATASET_REVISION"
mkdir -p "$layout/refs"
printf '%s\n' "$AGENTX_DATASET_REVISION" > "$layout/refs/main"
printf 'Use HF_HUB_CACHE=%s and HF_HUB_OFFLINE=1 during replay.\n' "$cache"
