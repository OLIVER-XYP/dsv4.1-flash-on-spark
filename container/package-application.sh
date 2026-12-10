#!/usr/bin/env bash
# Create an app-only image from an audited directory with exact TensorFold runtime files.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
source "$repo/config/pins.env.example"
payload=${1:?pass a directory containing opt/tensorfold with audited files}
image=${2:?pass an application image tag}
tf="$payload/opt/tensorfold"
for file in native/bin/tensorfold-native bin/tf-dsv41-lanes bin/tf-dsv41-rank-cache lib/libtfgrammar.so; do
    [[ -f "$tf/$file" ]] || { printf 'Missing application file %s\n' "$file" >&2; exit 1; }
done
test -f "$tf/share/doc/dsv4.1-flash-on-spark/NOTICE"
test -f "$tf/share/doc/dsv4.1-flash-on-spark/bin.sha256"
test -f "$tf/share/doc/dsv4.1-flash-on-spark/licenses/xgrammar-Apache-2.0.txt"
(cd "$tf" && sha256sum -c share/doc/dsv4.1-flash-on-spark/bin.sha256)
# An allowlist keeps runtime/NCCL, model files, and generator input data outside the public build context.
context=$(mktemp -d)
trap 'rm -rf "$context"' EXIT
mkdir -p "$context/opt/tensorfold"
for dir in native/bin bin lib share/doc/dsv4.1-flash-on-spark; do
    mkdir -p "$context/opt/tensorfold/$dir"
done
cp "$tf/native/bin/tensorfold-native" "$context/opt/tensorfold/native/bin/"
cp "$tf/bin/tf-dsv41-lanes" "$tf/bin/tf-dsv41-rank-cache" "$context/opt/tensorfold/bin/"
cp "$tf/lib/libtfgrammar.so" "$context/opt/tensorfold/lib/"
cp "$tf/share/doc/dsv4.1-flash-on-spark/"{LICENSE,NOTICE,bin.sha256} "$context/opt/tensorfold/share/doc/dsv4.1-flash-on-spark/"
cp -R "$tf/share/doc/dsv4.1-flash-on-spark/licenses" "$context/opt/tensorfold/share/doc/dsv4.1-flash-on-spark/"
docker build --platform linux/arm64 --tag "$image" --file "$repo/container/Dockerfile.app" \
    --build-arg "ENGINE_REF=$TENSORFOLD_REF" --build-arg "RECIPE_REF=$MIAAI_SOURCE_REF" "$context"
