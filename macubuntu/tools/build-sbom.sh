#!/usr/bin/env bash
# ============================================================================
# tools/build-sbom.sh — Emit an SBOM for the build artifacts
#
# Every field is read from an artifact or a pinned requirements file. Nothing is
# hand-listed, so the SBOM cannot drift from what was actually built.
#
# Emits: releases/sbom.spdx.json  (SPDX 2.3, JSON)
#        releases/SBOM.txt        (human summary)
#
# Usage: ./tools/build-sbom.sh [--out <dir>]
# ============================================================================
set -Eeuo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="$REPO_DIR/releases"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --out) OUT_DIR="$2"; shift 2 ;;
        -h|--help) sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "❌ unknown flag: $1" >&2; exit 2 ;;
    esac
done
mkdir -p "$OUT_DIR"

VERSION="$(python3 - <<'PY'
import tomllib, pathlib
with open("version.toml","rb") as fh:
    print(tomllib.load(fh)["release"]["semver"])
PY
)"
GIT_COMMIT="$(git -C "$REPO_DIR" rev-parse HEAD 2>/dev/null || echo unknown)"
CREATED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

python3 - "$REPO_DIR" "$OUT_DIR" "$VERSION" "$GIT_COMMIT" "$CREATED" <<'PY'
import hashlib, json, pathlib, re, sys

repo, out, version, commit, created = sys.argv[1:6]
repo, out = pathlib.Path(repo), pathlib.Path(out)

packages, files = [], []

def sha256(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

# 1. Built artifacts present in the output dir.
for art in sorted(out.glob("*")):
    if art.suffix in (".deb", ".pyz") or art.name.endswith(".tar.gz"):
        files.append({
            "SPDXID": f"SPDXRef-File-{re.sub(r'[^A-Za-z0-9.-]', '-', art.name)}",
            "fileName": f"./{art.name}",
            "checksums": [{"algorithm": "SHA256", "checksumValue": sha256(art)}],
            "fileTypes": ["BINARY"],
        })

# 2. Pinned runtime dependencies, straight from the requirements file.
req = repo / "features" / "celina" / "requirements.txt"
deps = []
if req.exists():
    for line in req.read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line or line.startswith("-"):
            continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;]+)", line)
        if m:
            deps.append((m.group(1), m.group(2)))
        else:
            deps.append((line, "UNPINNED"))

for name, ver in deps:
    lower = name.lower().replace("_", "-")
    packages.append({
        "SPDXID": f"SPDXRef-Package-{re.sub(r'[^A-Za-z0-9.-]', '-', lower)}",
        "name": name,
        "versionInfo": ver,
        "downloadLocation": "NOASSERTION",
        "licenseConcluded": "NOASSERTION",
        "licenseDeclared": "NOASSERTION",
        "copyrightText": "NOASSERTION",
        "supplier": "NOASSERTION",
        "externalRefs": [{
            "referenceCategory": "PACKAGE-MANAGER",
            "referenceType": "purl",
            "referenceLocator": f"pkg:pypi/{lower}@{ver}",
        }],
    })

unpinned = [n for n, v in deps if v == "UNPINNED"]

doc = {
    "spdxVersion": "SPDX-2.3",
    "dataLicense": "CC0-1.0",
    "SPDXID": "SPDXRef-DOCUMENT",
    "name": f"macubuntu-{version}",
    "documentNamespace": f"https://macubuntu.org/spdx/macubuntu-{version}-{commit[:12]}",
    "creationInfo": {
        "created": created,
        "creators": ["Tool: macubuntu tools/build-sbom.sh"],
        "comment": f"git commit {commit}",
    },
    "packages": [{
        "SPDXID": "SPDXRef-Package-macubuntu",
        "name": "macubuntu",
        "versionInfo": version,
        "downloadLocation": "NOASSERTION",
        "licenseConcluded": "NOASSERTION",
        "licenseDeclared": "NOASSERTION",
        "copyrightText": "NOASSERTION",
        "supplier": "Organization: macubuntu Maintainers",
        "filesAnalyzed": True,
        "hasFiles": [f["SPDXID"] for f in files],
    }, *packages],
    "files": files,
    "relationships": (
        [{"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
          "relatedSpdxElement": "SPDXRef-Package-macubuntu"}]
        + [{"spdxElementId": "SPDXRef-Package-macubuntu", "relationshipType": "DEPENDS_ON",
            "relatedSpdxElement": p["SPDXID"]} for p in packages]
    ),
}

(out / "sbom.spdx.json").write_text(json.dumps(doc, indent=2) + "\n")

lines = [
    f"macubuntu {version} — SBOM ({created})",
    f"git commit: {commit}",
    "",
    f"Artifacts ({len(files)}):",
]
for f in files:
    lines.append(f"  {f['fileName']:<44} sha256:{f['checksums'][0]['checksumValue']}")
lines += ["", f"Python dependencies ({len(packages)}):"]
for p in packages:
    lines.append(f"  {p['name']:<28} {p['versionInfo']}")
if unpinned:
    lines += ["", f"WARNING: {len(unpinned)} UNPINNED: {', '.join(unpinned)}"]
lines += ["", "licenses: NOASSERTION (not declared in requirements.txt)"]
(out / "SBOM.txt").write_text("\n".join(lines) + "\n")

print(f"✅ {out/'sbom.spdx.json'} ({len(packages)} packages, {len(files)} artifacts)")
if unpinned:
    print(f"⚠️  {len(unpinned)} unpinned dependency(ies): {', '.join(unpinned)}")
sys.exit(0)
PY

sha256sum "$OUT_DIR/sbom.spdx.json" > "$OUT_DIR/sbom.spdx.json.sha256"
echo "✅ SBOM written to $OUT_DIR/sbom.spdx.json + SBOM.txt"
