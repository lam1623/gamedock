#!/usr/bin/env bash
# Build GameDock's self-contained bundle at /opt/gamedock and package it as .deb, .rpm and Arch.
#
# GameDock starts its workers, game shortcuts and restarts as "<sys.executable> -m gamedock", so it
# is not frozen into one binary: the package ships a relocatable CPython (python-build-standalone,
# through uv) with the app and its hash-pinned wheels installed into it, at the fixed path the
# package installs to. Wheels are resolved for manylinux_2_34, so the bundle runs on any x86_64
# distribution with glibc 2.34 or newer; nfpm then wraps the same bundle for each package family.
#
# Usage, as root in a disposable container (it writes /opt/gamedock):
#   packaging/build.sh [output-dir]          (default: dist/)
# Needs uv and nfpm on PATH (packaging/tools.sh installs the pinned ones), curl and ca-certificates.
set -euo pipefail

PYTHON_VERSION=3.14.7
PLATFORM=x86_64-manylinux_2_34
PREFIX=/opt/gamedock

repo=$(cd "$(dirname "$0")/.." && pwd)
out=$(realpath -m "${1:-$repo/dist}")

[ "$(id -u)" = 0 ] || { echo "build.sh: run as root in a disposable container (it writes $PREFIX)" >&2; exit 1; }
[ ! -e "$PREFIX" ] || { echo "build.sh: $PREFIX already exists; use a fresh container" >&2; exit 1; }
for tool in uv nfpm; do
    command -v "$tool" >/dev/null || { echo "build.sh: $tool not found; run packaging/tools.sh first" >&2; exit 1; }
done

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export UV_CACHE_DIR="$work/cache" UV_PYTHON_INSTALL_DIR="$work/python" UV_NO_CONFIG=1

# 1. The interpreter, moved to its final path before anything is installed into it.
uv python install --no-bin --compile-bytecode "$PYTHON_VERSION"
mkdir -p "$PREFIX"
mv "$work/python/cpython-$PYTHON_VERSION-linux-x86_64-gnu" "$PREFIX/python"
python="$PREFIX/python/bin/python3"
"$python" -c "import sys; assert sys.prefix == '$PREFIX/python', sys.prefix"

# 2. Runtime dependencies, exactly as locked, then the app itself from a clean copy of the sources
#    (the build must not write into the checkout it was given).
uv pip install --python "$python" --break-system-packages --python-platform "$PLATFORM" \
    --require-hashes --no-build --compile-bytecode -r "$repo/packaging/requirements.txt"
mkdir "$work/src"
cp -a "$repo/pyproject.toml" "$repo/src" "$work/src/"
find "$work/src" -name __pycache__ -prune -exec rm -rf {} +
uv build --python "$python" --wheel --out-dir "$work/wheel" \
    --build-constraints "$repo/packaging/build-constraints.txt" --require-hashes "$work/src"
uv pip install --python "$python" --break-system-packages --no-deps --compile-bytecode "$work"/wheel/gamedock-*.whl
uv pip check --python "$python"

version=$("$python" -c 'import gamedock; print(gamedock.__version__)')
declared=$("$python" -c "import tomllib; print(tomllib.load(open('$repo/pyproject.toml', 'rb'))['project']['version'])")
[ "$version" = "$declared" ] || { echo "build.sh: gamedock.__version__ $version != pyproject $declared" >&2; exit 1; }
# Qt and libarchive load system libraries the build container does not have: packaging/verify.sh
# imports them on each target distribution instead.
"$python" -I -c 'import bs4, defusedxml, gamedock.cli, gamedock.desktop'

# 3. Packages. nfpm reads the bundle from $PREFIX and the version from the environment.
mkdir -p "$out"
export GAMEDOCK_VERSION="$version"
cd "$repo"
for packager in deb rpm archlinux; do
    nfpm package --config packaging/nfpm.yaml --packager "$packager" --target "$out/"
done
(cd "$out" && sha256sum -- *.deb *.rpm *.pkg.tar.zst > SHA256SUMS && cat SHA256SUMS)
# Leave the outputs owned by whoever owns the checkout (a local "docker run" mounts it as root).
chown -R "$(stat -c %u:%g "$repo")" "$out"
