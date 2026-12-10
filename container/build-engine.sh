#!/usr/bin/env bash
# Build the MiaAI public baseline or the recovered optimized source on Linux ARM64.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
source "$repo/config/pins.env.example"
variant=${1:?pass miaai or optimized}
image=${2:?pass a local engine image tag}
case "$variant" in
    miaai) revision=$MIAAI_BASELINE_REF ;;
    optimized) revision=$MIAAI_SOURCE_REF ;;
    *) printf 'Expected miaai or optimized\n' >&2; exit 2 ;;
esac
context=$(mktemp -d)
trap 'rm -rf "$context"' EXIT
recipe=$context/recipe
git init -q "$recipe"
git -C "$recipe" fetch --depth=1 "$MIAAI_REPO" "$revision"
git -C "$recipe" checkout -q --detach FETCH_HEAD
if [[ "$variant" == optimized ]]; then
    cp "$repo/patches/tensorfold-lab.patch" "$recipe/zig/patches/9999-tensorfold-lab.patch"
fi
mkdir -p "$context/build/zig"
sed -e '/^ARG SM=121$/a\
ARG TF_BUILD_JOBS=2
' -e 's/-j"$(nproc)" install native grammar/-j"${TF_BUILD_JOBS}" install native grammar/' \
    "$recipe/zig/Dockerfile" > "$context/build/Dockerfile"
cp -r "$recipe/zig/patches" "$context/build/zig/patches"
patches_hash=$(cd "$context/build" && LC_ALL=C sha256sum zig/patches/*.patch | sha256sum | cut -d ' ' -f 1)
docker build --platform linux/arm64 --tag "$image" \
    --build-arg "BASE_IMAGE=${RUNTIME_BASE_IMAGE:-$BASE_RUNTIME@$BASE_RUNTIME_ARM64_MANIFEST}" \
    --build-arg "TF_REPO=$TENSORFOLD_REPO" --build-arg "TF_REF=$TENSORFOLD_REF" \
    --build-arg "ZIG_VERSION=$ZIG_VERSION" --build-arg "ZIG_SHA256=$ZIG_SHA256" \
    --build-arg "TF_BUILD_JOBS=${TF_BUILD_JOBS:-2}" \
    --build-arg "PATCHES_HASH=$patches_hash" "$context/build"
