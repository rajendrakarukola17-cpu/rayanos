#!/usr/bin/env bash
# Shared version reader for macubuntu packaging scripts.
# Reads [release].semver from version.toml (single source of truth).

read_release_semver() {
    local repo_dir="${1:?repo_dir required}"
    local ver=""
    if [[ -f "$repo_dir/version.toml" ]]; then
        ver="$(awk '
            /^\[release\]/ { in_release=1; next }
            /^\[/ { in_release=0 }
            in_release && /^semver[[:space:]]*=/ {
                sub(/^semver[[:space:]]*=[[:space:]]*"/, "", $0)
                sub(/".*$/, "", $0)
                print $0
                exit
            }
        ' "$repo_dir/version.toml")"
    fi
    if [[ -z "$ver" && -f "$repo_dir/VERSION" ]]; then
        ver="$(tr -d '[:space:]' < "$repo_dir/VERSION")"
    fi
    printf '%s\n' "${ver:-4.4.0}"
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    read_release_semver "${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
fi
