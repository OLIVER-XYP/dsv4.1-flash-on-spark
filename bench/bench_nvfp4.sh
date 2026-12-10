#!/usr/bin/env bash
# AgentX replay entry point for the documented A/B and independent validation.
set -euo pipefail
umask 077
[[ ${1:-} == agentx ]] || { echo 'usage: bench_nvfp4.sh agentx {256k|1m} CLIENTS [SEND_SECONDS]' >&2; exit 2; }
variant=${2:?use 256k or 1m}
clients=${3:?supply the number of configured agent clients}
seconds=${4:-3600}
[[ $clients =~ ^[1-9][0-9]*$ && $seconds =~ ^[1-9][0-9]*$ ]]
case "$variant" in
  256k) dataset=semianalysis_cc_traces_weka_062126_256k; context=262144 ;;
  1m) dataset=semianalysis_cc_traces_weka_062126; context=1048576 ;;
  *) echo "Unknown dataset variant $variant" >&2; exit 2 ;;
esac
agentx=${AGENTX_BIN:-agentx}
api=${TF_BENCH_API:-http://127.0.0.1:18095}
model=${TF_MODEL_NAME:-DeepSeek-V4.1-Flash-1017}
tokenizer=${TF_TOKENIZER_DIR:?use the pinned NVIDIA snapshot directory}
out=${NVFP4_BENCH_DIR:-"$PWD/raw/${variant}-c${clients}-$(date -u +%Y%m%dT%H%M%SZ)"}
lock=${TF_BENCH_LOCK:-"$PWD/.benchmark.lock"}
mkdir -p "$out/artifacts"
out=$(cd "$out" && pwd)
exec 9>"$lock"
flock -n 9
"$agentx" --version >"$out/version.txt"
grep -qx '1.0.14' "$out/version.txt"
cmd=("$agentx" profile --scenario agentx --url "$api" --model "$model" --endpoint-type chat --streaming
     --tokenizer "$tokenizer" --tokenizer-trust-remote-code --public-dataset "$dataset" --max-context-length "$context"
     --concurrency "$clients" --benchmark-duration "$seconds" --benchmark-grace-period 900 --request-timeout-seconds 3600
     --cache-bust first_turn_prefix --random-seed 42 --server-metrics --server-metrics-formats json csv jsonl
     --output-artifact-dir "$out/artifacts")
printf '%q ' "${cmd[@]}" >"$out/command.txt"
printf '\n' >>"$out/command.txt"
curl -fsS --max-time 5 "$api/health" >"$out/health-before.json"
curl -fsS --max-time 5 "$api/metrics" >"$out/metrics-before.txt"
date -u -Iseconds >"$out/start-utc.txt"
status=0
"${cmd[@]}" >"$out/agentx.log" 2>&1 || status=$?
printf '%s\n' "$status" >"$out/status.txt"
date -u -Iseconds >"$out/end-utc.txt"
curl -fsS --max-time 5 "$api/health" >"$out/health-after.json" || true
curl -fsS --max-time 5 "$api/metrics" >"$out/metrics-after.txt" || true
(cd "$out" && find . -type f ! -name SHA256SUMS -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS)
exit "$status"
