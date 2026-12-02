# MCP supply-chain & pinning policy (WP3 / WP6)

Status: current engineering state. **No MCP server is enabled.** Pinning here
prevents *knowingly bad* starts; it is not an endorsement of any server, and
it is not a substitute for the schema-hash lock (`mcp_tools.lock.json`), which
stays empty until tools are pinned by a reviewed run.

## 1. What was wrong

The shipped `features/celina/config/mcp-servers.json` and the MCP catalog in
`autonomy/mcp_loader.py` referenced `@latest` installs, and shipped
`integrity: sha256:placeholder-verify-before-enable` — dead-letter pins that
looked reviewed but were never verified. Resolution as of this change:

- `mcp-git`, `mcp-fetch`, `mcp-time` (npm `mcp-server-{git,fetch,time}@latest`)
  resolved to npm's `0.0.1-security` **placeholder** packages (399-byte
  tarballs impersonating abandoned names). They were re-pinned to the official
  modelcontextprotocol **PyPI** reference servers via uvx:
  - `mcp-server-git==2026.11.27`  wheel sha256 `8a360969892c06388f6260c46ac1ceff3b6c10ecadfd35c5fc9ca0f8d35a36e3`
  - `mcp-server-fetch==2026.11.27` wheel sha256 `5e7aafb9077b5d3528a82d45292ef7d7453b65eb0995286ab5f2cb01582ba4ad`
  - `mcp-server-time==2026.11.27`  wheel sha256 `2166a84f10d0f0be374f1dd7346a022f68e6229332487a2040aafd9aa2616080`

  (Wheel hashes from the PyPI JSON API `digests.sha256` on 2026-12-01; the
  loader's cached-uvx path verifies exactly this value before caching.)
- `mcp-filesystem` `@modelcontextprotocol/server-filesystem@2.4.1`
  tarball sha256 `b8345a2ff1ccab2eb838a923f667e85b390c169898e5392849fce64559cb5d31`
- `mcp-memory` `@modelcontextprotocol/server-memory@2.2.2`
  tarball sha256 `5cb71952f73f86d58477dd5fbc78f2168a20b158221d8be201032d2015a182cf`
- `mcp-sequential-thinking` `@modelcontextprotocol/server-sequential-thinking@2.2.0`
  tarball sha256 `7179c26a1a9fe99769832daeb41477cdd1e80f6e2d0301528c5b39888becd22d`

  (npm tarball SHA-256 computed by this change over the exact bytes served by
  registry.npmjs.org for the dist-tag `latest` on 2026-12-01.)
- `activitywatch` (legacy section): **no registry-published package exists**
  under any checked npm/PyPI name. The bogus command was removed rather than
  pinning anything; the entry stays disabled and unstartable until a reviewed
  source and lock pin exist. Do not "fix" this by installing something.
- `homeassistant` (legacy section): real package, pinned
  `home-assistant-mcp-server@1.0.2`, tarball sha256
  `57294b6c93e476ae218a616018b2d59636aa286d6e0bc59a2116951aace80c17`.

All of these servers remain `enabled: false`. Enabling is a product + security
review decision, and still requires the schema lock below.

## 2. What is enforced in code

- `validate_server_policy()` rejects any spec whose command/args/install_cmd/
  integrity contains `@latest` or a `placeholder`/`verify-before-enable`
  token — on **both** spawn paths (MCPLoader and MCPManager, which now shares
  the same policy gate).
- stdio servers spawn only through `build_sandboxed_stdio_cmd()`; the
  `enable_sandbox=False` escape hatch and the `use_sandbox` constructor flag
  are removed. Missing bubblewrap ⇒ `MCPPolicyError`, never a raw spawn.
- Third-party stdio servers receive an allowlisted environment (PATH, HOME,
  USER, LOGNAME, LANG, LC_*, TERM, TMPDIR) plus only operator-declared
  `${VAR}` expansions — never the ambient environment.
- Tool schemas are pinned by SHA-256 in
  `system/capabilities/mcp_tools.lock.json`. Unpinned tools are quarantined
  (`discover_pinned_tools` skips them); a mismatch raises
  `MCPPolicyError` (MCP03 tool-poisoning alert); a corrupt lock fails closed.
- The lock file ships with **zero entries** — honest: no server has ever been
  run through a pinning ceremony here, so no schema hashes exist. Servers
  stay disabled rather than invent hashes.

## 3. What is NOT verified (read this before "fixing" anything)

- Registry launchers (uvx/npx) are now fail-closed on **both** spawn paths
  (WP6): `validate_server_policy` requires an exact version pin plus a real
  `sha256:<64-hex>` integrity hash, and neither MCPLoader nor MCPManager will
  spawn the original argv when hash-verified cached resolution fails — the
  previous fall-through (cold cache ⇒ unverified registry download) is closed.
  All recorded pins were re-verified against PyPI/npm on 2026-12-01
  (wheel digests and npm tarball SHA-256 all match, including the legacy
  `servers` section). Servers remain disabled; this changes nothing about
  enablement.
- The uvx cached path *does* verify the wheel SHA-256 before first cache use.
- The lock file proves nothing until populated from a real, reviewed server
  run; the catalog install commands are documentation, not provenance.
- `@latest` rejection is a lint, not a proof: a malicious registry response
  for a pinned version could still be bad (no registry signatures checked).
- No MCP traffic is exercised in CI here; red-team tests use fakes.

## 4. How to enable a server (owner procedure, not automatable)

1. Choose the server; obtain a reviewed source (upstream repo, pinned release).
2. Install/populate the cache via the loader (`resolve_cached_*`), which
   verifies wheel sha256 for uvx; record the npm tarball sha256 if applicable.
3. Run `discover_pinned_tools` against it; eyeball every schema;
   write the resulting `{server}__{tool}: sha256` entries into
   `mcp_tools.lock.json` (version 1). Bump nothing else.
4. Only then set `enabled: true` in `mcp-servers.json` **and** review the
   entry's blast radius (loopback-only? unshare-net? env keys?).
5. Record the enablement in the audit log via the broker path when it lands;
   until then, enabling an MCP server that can mutate the world is not
   supported by any verified gate.
