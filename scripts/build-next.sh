#!/usr/bin/env bash
set -euo pipefail

upstream=https://github.com/bottlesdevs/bottles-next.git
revision=156152b1fc3efbc9f55c89091957562c24383cab
destination=$(realpath -m -- "${1:-engine}")
source_archive=${2:-}
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT

git clone --filter=blob:none --no-checkout "$upstream" "$stage/next"
git -C "$stage/next" checkout --detach "$revision"
git -C "$stage/next" submodule update --init --recursive --depth 1
cargo build --manifest-path "$stage/next/Cargo.toml" --locked --release \
  --package bottles-cli --no-default-features
cargo build --manifest-path "$stage/next/Cargo.toml" --locked --release \
  --package bottles-winebridge --target x86_64-pc-windows-gnu
mkdir -p -- "$destination"
install -m 755 "$stage/next/target/release/bottles-cli" "$destination/bottles-next-cli"
install -m 644 "$stage/next/target/x86_64-pc-windows-gnu/release/bottles-winebridge.exe" "$destination/bottles-winebridge.exe"
install -m 644 "$stage/next/LICENSE" "$destination/LICENSE"
printf '%s\n' "$revision" > "$destination/upstream-revision"
if [[ -n $source_archive ]]; then
  mkdir -p -- "$(dirname -- "$source_archive")"
  tar -czf "$source_archive" --exclude=.git --exclude=next/target -C "$stage" next
fi
