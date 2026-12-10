#!/usr/bin/env bash
# Start one side of the matched replay after preparing the cluster via the upstream recipe.
set -euo pipefail
variant=${1:?use miaai or optimized}
clients=${2:?use 8 or 16}
case "$clients" in 8|16) ;; *) echo 'use C8 or C16' >&2; exit 2 ;; esac
repo=$(cd "$(dirname "$0")/.." && pwd)
source "$repo/config/pins.env.example"
cd "${MIAAI_RECIPE_DIR:?point to the prepared MiaAI recipe checkout}"
export NVFP4=1 MODEL_ID MODEL_REVISION
export CONTEXT=1048576 POOL=16777216 PARALLEL=16 DRAFTS=1
export HOST=127.0.0.1 PORT=18095 MASTER_PORT=29838
export CONTAINER_NAME=${CONTAINER_NAME:-tensorfold-dsv41-agentx-matched}
export PREPARE=0 WAIT_TIMEOUT=900
export GRAPHS=1 SIDE=1 PREFETCH=1 ENGRAM_AIO=1 RDMA=1
export TF_DS_L2_PREFETCH=1
export TEMPERATURE=1.0 TOP_P=1.0 TOP_K=20 THINKING=1 REASONING_EFFORT=max
export NCCL_SOCKET_FAMILY=AF_INET NCCL_CHANNELS=4 NCCL_ALGO=Ring SERVED_K=solo DRAFT_MS=25
export TF_DS_IDX_SHARD=1 TF_DS_IDX_RB=2 TF_DS_OWNER_GATHER=1 TF_DS_PAIR_SUM=1 TF_DS_QUARTER_HC=1
export TF_DS_PREFILL_YIELD=1 TF_DS_ENGRAM_RESIDENT=0
# Empty bridge configuration and no --learn arguments start without a persisted prefix store.
unset LEARN_HOST_DIR RANK0_PROFILE TF_DS_MOONCAKE_PORT TF_DS_MOONCAKE_IDLE_SECONDS
unset TF_DS_PREPASS TF_DS_PASS_MS TF_DS_ENGRAM_READ_AHEAD TF_DS_PREFILL_QUANTUM_CHUNKS
case "$variant" in
  miaai) export IMAGE="${MIAAI_IMAGE:?supply your upstream runtime with the site common transport}" ;;
  optimized)
    export IMAGE="${OPT_IMAGE:?supply your locally assembled runtime}"
    export TF_DS_PREFILL_QUANTUM_CHUNKS=2 TF_DS_ENGRAM_READ_AHEAD=1
    if [[ $clients == 8 ]]; then export TF_DS_PREPASS=1 TF_DS_PASS_MS=2.6,1.35; fi
    ;;
  *) echo 'use miaai or optimized' >&2; exit 2 ;;
esac
exec ./start-switchless.sh restart
