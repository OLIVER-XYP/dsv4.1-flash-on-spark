#!/usr/bin/env bash
# Package the pinned TensorFold executables and their distribution notices.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
source "$repo/config/pins.env.example"
payload=${1:?pass a directory containing opt/tensorfold with audited files}
image=${2:?pass an application image tag}
context=$(mktemp -d)
trap 'rm -rf "$context"' EXIT
target="$context/opt/tensorfold"
docs="$target/share/doc/dsv4.1-flash-on-spark"
mkdir -p "$docs"

python3 - "$repo/container/application-provenance.json" "$payload/opt/tensorfold" "$target" "$docs/bin.sha256" <<'PY'
import hashlib
import json
import shutil
import sys
from pathlib import Path

provenance, source, target, manifest = map(Path, sys.argv[1:])
checksums = []
for binary in json.loads(provenance.read_text())["files"]:
    name = binary["path"]
    destination = target / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / name, destination)
    destination.chmod(0o755)
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    if digest != binary["application_sha256"]:
        raise SystemExit(f"Application SHA-256 mismatch for {name}")
    checksums.append(f"{digest}  {name}\n")
manifest.write_text("".join(checksums))
PY

cp "$repo/LICENSE" "$docs/LICENSE"
# Preserve the project's original copyright line with the image-specific notice.
head -n 2 "$repo/NOTICE" > "$docs/NOTICE"
printf '\n' >> "$docs/NOTICE"
cat "$repo/container/NOTICE.app" >> "$docs/NOTICE"
while IFS= read -r file; do
    mkdir -p "$(dirname "$docs/licenses/$file")"
    cp "$repo/licenses/$file" "$docs/licenses/$file"
done < "$repo/container/application-licenses.txt"

docker build --load --platform linux/arm64 --tag "$image" --file "$repo/container/Dockerfile.app" \
    --build-arg "ENGINE_REF=$TENSORFOLD_REF" "$context"
