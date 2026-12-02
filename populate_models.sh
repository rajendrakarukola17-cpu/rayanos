#!/usr/bin/env bash
set -euo pipefail
# Run on a networked host (sandbox cannot reach huggingface.co).
# Requires: git-lfs installed, HF access.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"
export PYTHONPATH="$REPO_ROOT/macubuntu/features/celina${PYTHONPATH:+:$PYTHONPATH}"
python3 -m celina_pkg.download_models --all --verify-sha
echo "Models populated in models/. Restart Celina."
echo "Gear 0 ONNX backends activate automatically on next start."
