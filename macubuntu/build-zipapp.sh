#!/usr/bin/env bash
# ============================================================================
# build-zipapp.sh — Build a standalone Celina .pyz executable (zipapp)
#
# Produces: dist/celina-<semver>.pyz
# A self-contained, single-file executable bundling Celina + its Python deps.
# Zero install required — just `chmod +x` and run.
#
# Exit gate: .pyz must start and respond to --help offline.
# ============================================================================
set -Eeuo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"

# Canonical release semver from version.toml (single source of truth)
if command -v python3 >/dev/null 2>&1; then
    RELEASE_SEMVER="$(python3 -c "
import tomllib
with open('version.toml','rb') as fh:
    print(tomllib.load(fh)['release']['semver'])
")"
else
    echo "❌ python3 required for zipapp build" >&2
    exit 1
fi

DIST_DIR="$REPO_DIR/dist"
mkdir -p "$DIST_DIR"

# Source tree to bundle
SRC_DIR="$REPO_DIR/features/celina"

# Main entry point
MAIN_MODULE="celina_pkg.__main__:main"

# Build the zipapp
python3 -m zipapp \
    --compress \
    --python="/usr/bin/env python3" \
    --main="$MAIN_MODULE" \
    --output="$DIST_DIR/celina-$RELEASE_SEMVER.pyz" \
    "$SRC_DIR"

echo "✅ Built $DIST_DIR/celina-$RELEASE_SEMVER.pyz"

# Verify it starts offline.
#
# The .pyz bundles SOURCE, not dependencies (those are pinned in
# features/celina/requirements.txt), so the interpreter that runs this gate must
# already have them. Running the gate with bare /usr/bin/python3 made it fail on
# any machine without `requests` -- a green build reported as a failure. Run it
# in a throwaway venv built from the pinned requirements; if that is not
# possible (no network), say so instead of failing or silently skipping.
PYZ_RUNNER="${PYZ_RUNNER:-}"
CLEANUP_VENV=""
if [[ -z "$PYZ_RUNNER" ]]; then
    PYZ_VENV="$(mktemp -d)/pyzvenv"
    if python3 -m venv "$PYZ_VENV" >/dev/null 2>&1 &&
       "$PYZ_VENV/bin/python" -m pip install -q --disable-pip-version-check \
           -r "$SRC_DIR/requirements.txt" >/dev/null 2>&1; then
        PYZ_RUNNER="$PYZ_VENV/bin/python"
        CLEANUP_VENV="$PYZ_VENV"
    else
        rm -rf "$(dirname "$PYZ_VENV")"
        echo "⚠️  Could not build a dependency venv (offline?); start gate NOT RUN"
        echo "   Re-run with PYZ_RUNNER=/path/to/python that has requirements.txt installed."
        PYZ_RUNNER=""
    fi
fi

if [[ -z "$PYZ_RUNNER" ]]; then
    START_GATE="NOT RUN"
elif "$PYZ_RUNNER" "$DIST_DIR/celina-$RELEASE_SEMVER.pyz" --help >/tmp/pyz_help.out 2>&1; then
    echo "✅ .pyz starts and responds to --help (offline gate passed via $PYZ_RUNNER)"
    START_GATE="PASSED"
else
    echo "❌ .pyz failed to start — see /tmp/pyz_help.out"
    cat /tmp/pyz_help.out >&2
    exit 1
fi
[[ -n "$CLEANUP_VENV" ]] && rm -rf "$(dirname "$CLEANUP_VENV")"
export START_GATE

# SHA-256 for release manifest
sha256sum "$DIST_DIR/celina-$RELEASE_SEMVER.pyz" > "$DIST_DIR/celina-$RELEASE_SEMVER.pyz.sha256"
echo "✅ SHA-256 written to $DIST_DIR/celina-$RELEASE_SEMVER.pyz.sha256"
echo "   start gate: $START_GATE"

exit 0
