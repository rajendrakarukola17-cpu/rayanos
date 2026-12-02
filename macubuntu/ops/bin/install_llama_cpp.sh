#!/usr/bin/env bash
set -euo pipefail

# Install llama.cpp (llama-server + sleep-mode support) with AVX2 enabled.
# Usage: install_llama_cpp.sh [--prefix /usr/local]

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

# Build from source with AVX2 enabled
BUILD_DIR="${TMPDIR:-/tmp}/llama-cpp-build"
rm -rf "$BUILD_DIR"
git clone --depth 1 https://github.com/ggml-org/llama.cpp.git "$BUILD_DIR"

cmake -S "$BUILD_DIR" -B "$BUILD_DIR/build" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="$PREFIX" \
    -DGGML_AVX2=ON \
    -DLLAMA_BUILD_SERVER=ON \
    -DLLAMA_BUILD_TESTS=OFF

cmake --build "$BUILD_DIR/build" --target llama-server -j"$(nproc)"
sudo cmake --install "$BUILD_DIR/build" --prefix "$PREFIX"
rm -rf "$BUILD_DIR"

echo "llama-server installed to ${PREFIX}/bin/llama-server"
