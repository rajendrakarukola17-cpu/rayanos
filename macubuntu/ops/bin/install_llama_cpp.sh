#!/usr/bin/env bash
set -euo pipefail

# Install llama.cpp (llama-server + sleep-mode support) with AVX2 enabled.
# Usage: install_llama_cpp.sh [--prefix /usr/local]

# --- Pinned upstream (do not float on master) -----------------------------
# Release tag:    b13024
# Commit SHA:     2ed8d0971bdc7b488dd58d21fd6ce1a0dc2b5737
# Provenance (verified from the real source, retrieved 2026-12-06):
#   GitHub API  GET /repos/ggml-org/llama.cpp/git/refs/tags/b13024
#               -> object.type "commit", object.sha 2ed8d097... (lightweight tag)
#   GitHub API  GET /repos/ggml-org/llama.cpp/releases/tags/b13024
#               -> release page https://github.com/ggml-org/llama.cpp/releases/tag/b13024
# To bump: re-verify the new tag's commit via the same API, update both
# values together, and record the new provenance date. Never guess a SHA.
LLAMA_CPP_TAG="b13024"
LLAMA_CPP_COMMIT="2ed8d0971bdc7b488dd58d21fd6ce1a0dc2b5737"

PREFIX="${1:-/usr/local}"
if [[ "${1:-}" == "--prefix" && -n "${2:-}" ]]; then
    PREFIX="$2"
fi

if command -v llama-server >/dev/null 2>&1; then
    echo "llama-server already installed at $(command -v llama-server)"
    exit 0
fi

# Try package manager first if available
if command -v apt-get >/dev/null 2>&1 && apt-cache show llama.cpp >/dev/null 2>&1; then
    sudo apt-get update -qq
    sudo apt-get install -y llama.cpp
    if command -v llama-server >/dev/null 2>&1; then
        echo "Installed llama-server via apt-get"
        exit 0
    fi
fi

# Build from source with AVX2 enabled, pinned to the release above.
BUILD_DIR="${TMPDIR:-/tmp}/llama-cpp-build"
rm -rf "$BUILD_DIR"
git clone --depth 1 --branch "$LLAMA_CPP_TAG" https://github.com/ggml-org/llama.cpp.git "$BUILD_DIR"

# The clone must be exactly the pinned commit — a moved tag or a
# substituted mirror fails here, before anything is built.
ACTUAL_COMMIT="$(git -C "$BUILD_DIR" rev-parse HEAD)"
if [[ "$ACTUAL_COMMIT" != "$LLAMA_CPP_COMMIT" ]]; then
    echo "ERROR: llama.cpp checkout is $ACTUAL_COMMIT, expected pinned $LLAMA_CPP_COMMIT (tag $LLAMA_CPP_TAG)" >&2
    rm -rf "$BUILD_DIR"
    exit 1
fi

cmake -S "$BUILD_DIR" -B "$BUILD_DIR/build" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="$PREFIX" \
    -DGGML_AVX2=ON \
    -DLLAMA_BUILD_SERVER=ON \
    -DLLAMA_BUILD_TESTS=OFF

cmake --build "$BUILD_DIR/build" --target llama-server -j"$(nproc)"
sudo cmake --install "$BUILD_DIR/build" --prefix "$PREFIX"
rm -rf "$BUILD_DIR"

# The built binary must report the pinned build: llama-server --version
# prints "version: <build-number> (<short-commit>)". Accept either the
# pinned short commit or the release build number (tag b13024 -> 13024);
# anything else means the installed binary is not what was pinned.
VERSION_OUT="$("${PREFIX}/bin/llama-server" --version 2>&1 || true)"
if [[ "$VERSION_OUT" != *"${LLAMA_CPP_COMMIT:0:8}"* && "$VERSION_OUT" != *"${LLAMA_CPP_TAG#b}"* ]]; then
    echo "ERROR: installed llama-server version does not match the pin (tag $LLAMA_CPP_TAG, commit $LLAMA_CPP_COMMIT)" >&2
    echo "  llama-server --version said: ${VERSION_OUT:-<no output>}" >&2
    exit 1
fi
echo "Verified llama-server version matches pin: $VERSION_OUT"

echo "llama-server installed to ${PREFIX}/bin/llama-server"
