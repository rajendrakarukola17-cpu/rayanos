# Contributing to `macubuntu` / Celina

## One-Command Dev & Test Loop

Run the non-root Python 3.12 test container:
```bash
make test
```

Or run the ops-layer verification gates directly:
```bash
bash macubuntu/ops/bin/verify_layer.sh
```

## Rules
- Do not edit protected files listed in `macubuntu/selfimprove/protected_hashes.json` without explicit owner approval.
- Never commit secrets, `.env` files, or raw logs.
- Every bug fix must include a regression test.
