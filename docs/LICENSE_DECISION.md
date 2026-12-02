# License Decision Memo (`macubuntu` / Celina AI OS)

The repository currently has no root `LICENSE` file. Before publishing a release, the owner should choose one of the following options:

| Option | Summary | Consequence for a security-sensitive OS project |
| --- | --- | --- |
| **MIT** | Permissive; allows commercial/closed-source reuse with attribution and no warranty. | Maximum adoption; downstream forks do not have to share security fixes. |
| **Apache-2.0** | Permissive with explicit patent grant and NOTICE/modification tracking. | Good balance for enterprise/OS tooling; includes patent retaliation clause. |
| **GPL-3.0** | Strong copyleft; derivative works must also be GPL-3.0. | Ensures security fixes in forks remain open, but restricts proprietary embedding. |
| **Proprietary / All Rights Reserved** | No redistribution or modification without explicit license. | Full control, but blocks community contributions and `.deb` redistribution. |

**Next step**: Owner selects one option and commits the corresponding `LICENSE` file at the repo root.
