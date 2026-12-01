#!/usr/bin/env bash
# Shared version reader for macubuntu packaging scripts.
# Reads [release].semver from version.toml (single source of truth).
# Fails nonzero with a clear message if [release].semver is absent or malformed.

read_release_semver() {
    local repo_dir="${1:?repo_dir required}"
    local ver=""
    if [[ ! -f "$repo_dir/version.toml" ]]; then
        echo "❌ read_release_semver: missing $repo_dir/version.toml" >&2
        return 1
    fi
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
    if [[ -z "$ver" ]]; then
        echo "❌ read_release_semver: [release].semver is absent in $repo_dir/version.toml" >&2
        return 1
    fi
    if [[ ! "$ver" =~ ^[0-9]+\.[0-9]+\.[0-9]+([a-zA-Z0-9.+~.-]*)?$ ]]; then
        echo "❌ read_release_semver: malformed [release].semver '$ver' in $repo_dir/version.toml" >&2
        return 1
    fi
    printf '%s\n' "$ver"
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    read_release_semver "${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
fi
