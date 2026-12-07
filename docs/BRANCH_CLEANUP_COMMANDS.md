# Branch cleanup — verified-merged branches (owner runs)

These branches are verified merged via `gh pr list --state merged` (100 most recent merged PRs, all squash-merged; `git branch --merged` unreliable). Dependabot branches excluded (owner may keep 5). Current `arena/8702795e-rayanos` excluded (open PR #153, rebased on `66eb457` — main already contains Wave 4 via #163). Previously open `arena/24477946` (#155 `d13aeaa` merged), `arena/aec2c88e` (#156 `8726258` `0320e71` merged), `arena/873f7c55` (#158 `a77caae` `1b69d68` merged) are **now MERGED on `a77caae`→`66eb457`** and added to delete list (owner may now delete; #163 already on `66eb457`).

Owner: review each name, then run (total 56 branches — 53 prior + 3 now-merged `arena/24477946-rayanos` `arena/aec2c88e-rayanos` `arena/873f7c55-rayanos`):

```bash
git push origin --delete agent1/core-data-integrity agent3/a3-01-03-05-env-and-timeouts arena/24477946-rayanos arena/aec2c88e-rayanos arena/873f7c55-rayanos agent3/b608-and-unit-hardening agent3/g1-g4-design-revision agent3/g2-g3-uid agent3/truth-doc-ids agent3/truth-doc-labels agent3/w1-w2-wayland-and-stderr agent4/autonomy-ry06 arena/024b1175-rayanos arena/0cdb4bf1-rayanos arena/12c407be-rayanos arena/1754a232-rayanos arena/1b78cce9-rayanos arena/1c6a678f-rayanos arena/1de85154-rayanos arena/20371cea-rayanos arena/24742cf4-rayanos arena/2b0c50e0-rayanos arena/2b497251-rayanos arena/311e0d78-rayanos arena/38160e9c-rayanos arena/3f701a95-rayanos arena/40bc6006-rayanos arena/48cc5f1e-rayanos arena/4a4d2f2a-rayanos arena/5e09a2b9-rayanos arena/69e07323-rayanos arena/6f7abc2a-rayanos arena/6fd47dc5-rayanos
```

```bash
git push origin --delete arena/7eb83390-rayanos arena/8bcefd67-rayanos arena/8cf77c91-rayanos arena/8d85aaaf-rayanos arena/8de258f9-rayanos arena/92a7d5a5-rayanos arena/936beb41-rayanos arena/978b7503-rayanos arena/999f80f9-rayanos arena/a383fa4f-rayanos arena/af020097-rayanos arena/b6002194-rayanos arena/b6f04ece-rayanos arena/b85b7aac-rayanos arena/c845a9c7-rayanos arena/de932527-rayanos arena/dead2281-rayanos arena/e41bc7a8-rayanos arena/e793b781-rayanos arena/eec8b006-rayanos arena/f06f0451-rayanos arena/f1b18ffe-rayanos arena/fb0eb344-rayanos
```

Use `gh pr view <num> --json headRefName,mergedAt` to verify before deleting.
Do **NOT** delete until this branch's PR merges.
