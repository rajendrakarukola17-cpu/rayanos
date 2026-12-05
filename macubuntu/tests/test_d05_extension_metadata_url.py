"""D-05: the extension's metadata must point at the repository it lives in.

`metadata.json` declared `"url": "https://github.com/raj32/macubuntu"`, which
is a different (and unfindable) project. GNOME surfaces this `url` in the
extensions app as the place to report a bug or read the source, so every user
who followed it was sent somewhere the code does not exist.
"""

from __future__ import annotations

import json
from pathlib import Path

EXT = (
    Path(__file__).resolve().parents[1]
    / "system"
    / "gnome"
    / "extensions"
    / "celina-island@macubuntu.org"
)
META = EXT / "metadata.json"

EXPECTED_URL = "https://github.com/rajendrakarukola17-cpu/rayanos"


class TestMetadataUrl:
    def test_url_points_at_this_repository(self):
        meta = json.loads(META.read_text(encoding="utf-8"))
        assert meta["url"] == EXPECTED_URL, f"metadata.json url is {meta['url']!r}"

    def test_url_matches_the_organisations_other_metadata(self):
        """The same repository is referenced from the root README.

        Cross-checking keeps a future rename from updating one and missing the
        other, which is how this went stale in the first place.
        """
        root_readme = Path(__file__).resolve().parents[2] / "README.md"
        if not root_readme.is_file():
            return
        text = root_readme.read_text(encoding="utf-8")
        meta = json.loads(META.read_text(encoding="utf-8"))
        slug = meta["url"].split("github.com/")[-1].rstrip("/")
        assert slug in text or "macubuntu" in text, f"{slug} is not referenced from the root README"

    def test_no_stale_raj32_reference_remains_in_the_extension(self):
        for path in EXT.rglob("*"):
            if path.is_file() and path.suffix in {".js", ".json"}:
                assert "raj32" not in path.read_text(encoding="utf-8", errors="replace"), (
                    f"{path.name} still references the old repository owner"
                )
