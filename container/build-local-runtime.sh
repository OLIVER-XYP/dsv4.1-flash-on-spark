#!/usr/bin/env bash
# Assemble on the Spark operator's NVIDIA base and host-supplied transport library.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
source "$repo/config/pins.env.example"
app_image=${1:?pass an application image tag or immutable manifest reference}
output_image=${2:?pass a tag for the locally assembled runtime}
nccl=${NCCL_LIBRARY:?set NCCL_LIBRARY to the site libnccl.so.2.30.7}
context=$(mktemp -d)
trap 'rm -rf "$context"' EXIT
mkdir "$context/nccl"
cp -L "$nccl" "$context/nccl/libnccl.so.2.30.7"
actual=$(sha256sum "$context/nccl/libnccl.so.2.30.7" | cut -d ' ' -f 1)
if [[ "$actual" != "$NCCL_OVERLAY_SHA256" ]]; then
    printf 'NCCL differs from the matched experiment (%s).\n' "$actual" >&2
    [[ ${ALLOW_DIFFERENT_NCCL:-0} == 1 ]] || exit 1
fi
ln -s libnccl.so.2.30.7 "$context/nccl/libnccl.so.2"
ln -s libnccl.so.2 "$context/nccl/libnccl.so"
docker build --platform linux/arm64 --tag "$output_image" \
    --build-arg "BASE_IMAGE=${RUNTIME_BASE_IMAGE:-$BASE_RUNTIME@$BASE_RUNTIME_ARM64_MANIFEST}" \
    --build-arg "APP_IMAGE=$app_image" --file "$repo/container/Dockerfile.runtime" "$context"
