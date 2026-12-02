#!/usr/bin/env bash
set -euo pipefail
# Run on a networked host (sandbox cannot reach huggingface.co).
# Requires: git-lfs installed, HF access.
#
# Honest verification status: every manifest entry is currently UNPINNED
# (no trusted SHA-256 recorded), so the default --all --verify-sha run
# FAILS CLOSED and downloads nothing. That is deliberate. To fetch anyway
# and merely record the computed hashes for later pinning, pass the
# explicit opt-in, e.g.:
#   ./populate_models.sh --all --verify-sha --allow-unpinned
# Any arguments you pass are forwarded verbatim to download_models
# (--gear0 / --main-brain / --specialists / --all / --only NAME ...).
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"
export PYTHONPATH="$REPO_ROOT/macubuntu/features/celina${PYTHONPATH:+:$PYTHONPATH}"
if [[ $# -eq 0 ]]; then
  echo "populate_models: defaulting to --all --verify-sha (fails closed while hashes are unpinned;" >&2
  echo "populate_models: pass --allow-unpinned explicitly to accept unverified hashes)." >&2
  python3 -m celina_pkg.download_models --all --verify-sha
else
  python3 -m celina_pkg.download_models "$@"
fi
echo "Models populated in models/. Restart Celina."
echo "Backends activate automatically on next start where real model files exist;"
echo "check 'python3 -m celina_pkg.control doctor' for real vs fallback status."
