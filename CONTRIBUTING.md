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

## Assertion Quality

Prefer behavior assertions over weak/truthiness assertions. Avoid:

| Weak pattern | Why it's weak | Better alternative |
|-------------|--------------|-------------------|
| `assert True` | Verifies nothing | Remove the test or assert real behavior |
| `assert x` / bare truthiness | Passes on any truthy value (non-empty string, non-zero number, etc.) | `assert x == expected_value` or `assert x is expected_singleton` |
| `assert x is not None` | Only checks existence, not correctness | `assert x == expected_value` or check specific attributes |
| `assert x is True` / `assert x is False` | Overly strict on truthy/falsy values | `assert x` / `assert not x` for boolean intent, or compare to expected value |

Files flagged as `structural` (asserting against source text via `read_text()`/`read()`) should carry the `@pytest.mark.structural` marker and are excluded from "security-verified" coverage claims.

Run the full suite with `pytest -m "not structural"` to exclude structural tests from security-critical runs.
