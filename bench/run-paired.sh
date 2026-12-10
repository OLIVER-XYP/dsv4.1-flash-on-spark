#!/usr/bin/env bash
# Collect the four AgentX legs on a dedicated, prepared four-Spark cluster.
set -euo pipefail
umask 077
repo=$(cd "$(dirname "$0")/.." && pwd)
site=${1:?pass your benchmark site configuration}
output=${2:?pass a new directory for the raw receipts}
[[ ! -e "$output" ]] || { printf 'Output already exists: %s\n' "$output" >&2; exit 2; }
source "$repo/config/pins.env.example"
set -a
source "$site"
set +a
: "${AGENTX_BIN:?}" "${MIAAI_IMAGE:?}" "${OPT_IMAGE:?}" "${MIAAI_RECIPE_DIR:?}" "${TF_TOKENIZER_DIR:?}"
: "${BENCH_WORKER1:?}" "${BENCH_WORKER2:?}" "${BENCH_WORKER3:?}" "${HF_HUB_CACHE:?}"
workers=("$BENCH_WORKER1" "$BENCH_WORKER2" "$BENCH_WORKER3")
export TF_BENCH_API=http://127.0.0.1:18095 HF_HUB_OFFLINE=1
export CONTAINER_NAME=tensorfold-dsv41-agentx-matched
exec 8>"$MIAAI_RECIPE_DIR/.benchmark.lock"
flock -n 8
(cd "$TF_TOKENIZER_DIR" && sha256sum -c "$repo/config/model-metadata.sha256")
test "$(cat "$HF_HUB_CACHE/datasets--semianalysisai--cc-traces-weka-062126-256k/refs/main")" = "$AGENTX_DATASET_REVISION"
test "$("$AGENTX_BIN" --version)" = "$AGENTX_VERSION"
mkdir -p "$output"
output=$(cd "$output" && pwd)
samplers=()
started=0
stop_samplers() {
    local pid
    for pid in "${samplers[@]}"; do kill "$pid" 2>/dev/null || true; done
    for pid in "${samplers[@]}"; do wait "$pid" 2>/dev/null || true; done
    samplers=()
}
stop_group() {
    (cd "$MIAAI_RECIPE_DIR" && ./stop.sh)
}
cleanup() {
    stop_samplers
    if [[ "$started" == 1 ]]; then stop_group || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
for pair in 'miaai 8' 'optimized 8' 'miaai 16' 'optimized 16'; do
    read -r variant clients <<<"$pair"
    phase="$output/$variant-c$clients"
    mkdir -p "$phase"
    export STATE_DIR="$output/launch-state" LOG_DIR="$phase/launcher-logs"
    started=1
    "$repo/bench/start-leg.sh" "$variant" "$clients" >"$phase/launch.log" 2>&1
    python3 "$repo/bench/sample-http.py" "$TF_BENCH_API" >"$phase/server-gauges.jsonl" 8>&- &
    samplers+=("$!")
    python3 -u "$repo/bench/resource-sample.py" >"$phase/rank0-resources.jsonl" 8>&- &
    samplers+=("$!")
    for index in "${!workers[@]}"; do
        rank=$((index + 1))
        ssh -o BatchMode=yes -o ConnectTimeout=8 -o ServerAliveInterval=10 -o ServerAliveCountMax=2 \
            "${workers[index]}" python3 -u - <"$repo/bench/resource-sample.py" \
            >"$phase/rank${rank}-resources.jsonl" 2>"$phase/rank${rank}-resources.stderr" 8>&- &
        samplers+=("$!")
    done
    status=0
    NVFP4_BENCH_DIR="$phase/agentx" TF_BENCH_LOCK="$output/harness.lock" \
        timeout --kill-after=45s 9500s "$repo/bench/bench_nvfp4.sh" agentx 256k "$clients" 3600 || status=$?
    stop_samplers
    printf '%s\n' "$status" >"$phase/agentx.status"
    printf '%s\t%s\t%s\n' "$variant" "$clients" "$status" >>"$output/phases.tsv"
    stop_group
    started=0
done
