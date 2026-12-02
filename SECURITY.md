# Security Policy

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.
Report vulnerabilities privately to the repository owner via GitHub Security Advisories (`Security` → `Advisories` → `Report a vulnerability`).

## Fail-Closed Model
- Approval-requiring actions deny by default when no trusted approval issuer is present (`celina_pkg/approval.py`).
- Protected core files are hash-pinned in `macubuntu/selfimprove/protected_hashes.json`.
