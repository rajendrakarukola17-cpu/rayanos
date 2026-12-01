"""Direct knowledge-seeding paths deny writes without a broker-owned executor."""

from unittest.mock import MagicMock

import pytest
pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import seed_knowledge


@pytest.mark.parametrize("entry", ["bundle", "corpus", "soul", "user"])
def test_live_seed_is_denied_before_files_or_database(monkeypatch, tmp_path, entry):
    """No default DB, explicit DB method or source-file read is reached."""
    called = []
    monkeypatch.setattr(seed_knowledge.memory, "get_db", lambda: called.append("get_db"))
    db = MagicMock()
    path = tmp_path / "does-not-exist"
    with pytest.raises(PermissionError, match="broker"):
        if entry == "bundle":
            seed_knowledge.run_seed_bundle(path)
        elif entry == "corpus":
            seed_knowledge.seed_corpus(path, db=db)
        elif entry == "soul":
            seed_knowledge.seed_soul_md(db, path)
        else:
            seed_knowledge.seed_user_md(db, path)
    assert called == []
    assert db.mock_calls == []
    assert list(tmp_path.iterdir()) == []


def test_dry_run_still_works_without_broker(monkeypatch, tmp_path):
    """An explicit simulation never acquires or initializes the database."""
    def deny_db():
        raise AssertionError("dry-run acquired DB")

    monkeypatch.setattr(seed_knowledge.memory, "get_db", deny_db)
    result = seed_knowledge.run_seed_bundle(tmp_path, dry_run=True)
    assert result["dry_run"]
    assert result["total_writes"] == 0
