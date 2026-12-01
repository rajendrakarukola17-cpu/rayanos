# rayanos

Turn **Ubuntu 26.04 LTS** into a hardened, macOS-like desktop ecosystem with
**Celina**, a local-first AI assistant built into the OS.

> The project lives in **[`macubuntu/`](macubuntu/)**. This file exists because
> GitHub only renders a README at the repository root — the full documentation
> (architecture, compatibility, limitations, changelog) is in
> [`macubuntu/README.md`](macubuntu/README.md).

## Quick start

```bash
git clone https://github.com/rajendrakarukola17-cpu/rayanos.git
cd rayanos/macubuntu

# 1. Validate the host (read-only)
./ops/bin/preflight.sh --strict
python3 ops/bin/check_deps.py
./ops/tests/smoke_test.sh

# 2. Preview, then install the core
./ops/bin/install_features.sh --dry-run --core-only
./ops/bin/install_features.sh --core-only

# 3. Add optional continuity features, one at a time
./ops/bin/install_features.sh --enable airdrop
./ops/bin/install_features.sh --enable airplay
./ops/bin/install_features.sh --enable iphone-mirror

# 4. Verify (and roll back if needed)
./ops/bin/health_check.sh
./ops/bin/rollback.sh <feature> --dry-run
```

The full system install (appearance, kernel, ZRAM, security, Celina, verify) is
still the staged orchestrator:

```bash
./install.sh --dry-run          # zero side effects, every profile
./install.sh --profile default-8gb
./install.sh --doctor           # read-only health check
```

## Feature matrix

| Feature | External dependencies | Status |
| --- | --- | --- |
| `core` | `python3` (≥3.12), `python3-pip`, `python3-venv` | ✅ available — `--core-only` |
| `celina-ai` | enables `celina.service` + `celina-eventd.service` | ✅ available |
| `airdrop` | `flatpak` + `org.localsend.localsend_app` (LAN only) | ✅ available |
| `airplay` | `shairport-sync` (audio), `uxplay` (video, not in every archive), `avahi-daemon` | ✅ available |
| `iphone-mirror` | `scrcpy` + `adb` (Android), `libimobiledevice-utils`, `ifuse`, `usbmuxd`, `v4l2loopback-dkms` (needs MOK for Secure Boot) | ✅ available |

`⬜` is impossible to report honestly from a file — the registry is the source of
truth and `./ops/bin/install_features.sh --status` prints the live state of this
machine.

## Documentation map

| Document | What it covers |
| --- | --- |
| [`macubuntu/README.md`](macubuntu/README.md) | project overview, macOS-parity matrix, full install guide |
| [`macubuntu/ARCHITECTURE.md`](macubuntu/ARCHITECTURE.md) | stage-by-stage design, security invariants |
| [`macubuntu/ops/README.md`](macubuntu/ops/README.md) | the install/rollback/health layer |
| [`macubuntu/ops/DEPLOY.md`](macubuntu/ops/DEPLOY.md) | staged rollout + rollback playbook |
| [`macubuntu/ops/FIXES.md`](macubuntu/ops/FIXES.md) | prioritized defect backlog with file:line |
| [`macubuntu/ops/AUDIT_SECRETS.md`](macubuntu/ops/AUDIT_SECRETS.md) | **read before publishing this repo** |
| [`macubuntu/LIMITATIONS.md`](macubuntu/LIMITATIONS.md) | what this project cannot do (and will not pretend to) |

## Configuration

Runtime configuration is **not** a committed `.env`. Celina reads
`~/.config/celina/env` (mode 0600) provisioned from
[`macubuntu/features/celina/config/env.template`](macubuntu/features/celina/config/env.template);
provider keys belong in the desktop keyring, not in files.

## Contributing

```bash
cd macubuntu
./ops/bin/verify_layer.sh     # bash -n, shellcheck, JSON, deps, self-test, smoke
```

## License

TBD.
