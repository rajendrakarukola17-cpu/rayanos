# Branch Protection Recommendations (`main`)

To enforce CI and security review on `main`, enable the following branch protection rules in GitHub Settings → Branches:

1. **Require a pull request before merging**
   - Require approvals: `1`
   - Dismiss stale pull request approvals when new commits are pushed
   - Require review from Code Owners (`CODEOWNERS`)
2. **Require status checks to pass before merging**
   - Require branches to be up to date before merging
   - Required status checks:
     - `lint` (`celina-ci.yml`)
     - `test` (`celina-ci.yml`)
     - `security` (`celina-ci.yml`)
     - `lint-and-security-tests` (`ci.yml`)
     - `install / rollback / health layer` (`ops-layer.yml`)
     - `macubuntu test suite` (`ops-layer.yml`)
3. **Restrict force pushes & deletions** on `main`.
