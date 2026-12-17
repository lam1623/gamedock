#!/usr/bin/env bash
# Install the pinned packaging tools (uv, nfpm) into a directory, verifying their release checksums.
# Usage: packaging/tools.sh <bin-dir>. Needs curl and tar; used by CI and by local container builds.
set -euo pipefail

UV_VERSION=0.13.17
UV_SHA256=aed32e5d7f83da8d91dc5cd266791282eb2c4d0393ae825d26786d1cf72ac55c
NFPM_VERSION=2.49.2
NFPM_SHA256=494554fc9105c0bcea5c5e8e6cb9b4ac155ff5b22f27501c9e9e8d8803ca1c15

bin=${1:?usage: packaging/tools.sh <bin-dir>}
[ "$(uname -m)" = x86_64 ] || { echo "packaging/tools.sh: only x86_64 is supported" >&2; exit 1; }
mkdir -p "$bin"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fetch() {  # fetch <url> <sha256> <file>
    curl --fail --silent --show-error --location --retry 3 --output "$work/$3" "$1"
    echo "$2  $work/$3" | sha256sum --check --quiet
}

fetch "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-x86_64-unknown-linux-gnu.tar.gz" \
    "$UV_SHA256" uv.tar.gz
tar -xzf "$work/uv.tar.gz" -C "$work"
install -m 0755 "$work/uv-x86_64-unknown-linux-gnu/uv" "$bin/uv"

fetch "https://github.com/goreleaser/nfpm/releases/download/v$NFPM_VERSION/nfpm_${NFPM_VERSION}_Linux_x86_64.tar.gz" \
    "$NFPM_SHA256" nfpm.tar.gz
tar -xzf "$work/nfpm.tar.gz" -C "$work" nfpm
install -m 0755 "$work/nfpm" "$bin/nfpm"

"$bin/uv" --version
echo "nfpm $("$bin/nfpm" --version 2>&1 | sed -n 's/^GitVersion: *//p')"
