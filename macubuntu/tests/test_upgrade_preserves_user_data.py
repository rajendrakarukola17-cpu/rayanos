"""Real upgrade test: user data survives the v4.3 -> v4.4 state upgrade.

Seeds an installed-state tree on a temp prefix — an old-schema config,
a SQLite database containing actual user rows, a learned skill file and
a secrets file — then runs the same state_ops.migrate_state the
installer --upgrade path runs (live, not dry-run) and asserts every
byte of user data is still there afterwards. Temp dirs only; no real
HOME, no real installer run.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

MACUBUNTU = Path(__file__).resolve().parent.parent


def _seed_install(tmp_path: Path) -> tuple[Path, Path]:
    cfg_dir = tmp_path / ".config" / "celina"
    cfg_dir.mkdir(parents=True)
    schema_file = cfg_dir / "neural-schema.json"
    schema_file.write_text(
        json.dumps(
            {
                "schema_version": "4.3",
                "persona": {"name": "Nova", "nickname": "Novi"},
                "security_policy": {
                    "tier1_auto_tools": ["get_system_info", "write_file"],
                    "tier2_approval_tools": ["run_shell"],
                    "protected_paths": ["/etc"],
                },
                "tool_domains": {"core": {"tools": ["get_system_info"]}},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    data_dir = tmp_path / ".local" / "share" / "celina"
    data_dir.mkdir(parents=True)
    # A user database with real rows the upgrade must not lose.
    con = sqlite3.connect(data_dir / "memory.db")
    con.execute("CREATE TABLE user_facts (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO user_facts VALUES ('coffee', 'oat flat white')")
    con.execute("INSERT INTO user_facts VALUES ('editor', 'vim')")
    con.commit()
    con.close()
    # A learned skill and a secrets file, as an installed system has.
    skill = data_dir / "skills" / "morning-brief" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("# Morning brief\nSummarise my day at 07:00.\n", encoding="utf-8")
    secrets = tmp_path / ".config" / "celina" / "secrets.env"
    secrets.write_text("EXAMPLE_TOKEN=not-a-real-secret\n", encoding="utf-8")
    return schema_file, data_dir


def _user_facts(db: Path) -> dict[str, str]:
    con = sqlite3.connect(db)
    try:
        return dict(con.execute("SELECT key, value FROM user_facts").fetchall())
    finally:
        con.close()


def test_upgrade_preserves_user_data(tmp_path):
    from celina_pkg import state_ops

    schema_file, data_dir = _seed_install(tmp_path)
    skill_bytes = (data_dir / "skills" / "morning-brief" / "SKILL.md").read_bytes()
    secret_bytes = (tmp_path / ".config" / "celina" / "secrets.env").read_bytes()
    template = MACUBUNTU / "features" / "celina" / "config" / "neural-schema.json"

    rep = state_ops.migrate_state(
        dry_run=False,
        schema_path=schema_file,
        template_schema_path=template,
        base_dir=data_dir,
    )
    assert rep["schema_version_before"] == "4.3"
    assert rep["schema_version_after"] == "4.4"

    # The rows, the skill and the secret all survive byte-for-byte.
    assert _user_facts(data_dir / "memory.db") == {
        "coffee": "oat flat white",
        "editor": "vim",
    }
    assert (data_dir / "skills" / "morning-brief" / "SKILL.md").read_bytes() == skill_bytes
    assert (tmp_path / ".config" / "celina" / "secrets.env").read_bytes() == secret_bytes

    # Customised persona survives the deep merge; schema really upgraded.
    upgraded = json.loads(schema_file.read_text(encoding="utf-8"))
    assert upgraded["schema_version"] == "4.4"
    assert upgraded["persona"]["name"] == "Nova"
    assert upgraded["persona"]["nickname"] == "Novi"

    # Idempotent: a second upgrade run still loses nothing.
    rep2 = state_ops.migrate_state(
        dry_run=False,
        schema_path=schema_file,
        template_schema_path=template,
        base_dir=data_dir,
    )
    assert rep2["schema_version_before"] == "4.4"
    assert _user_facts(data_dir / "memory.db")["coffee"] == "oat flat white"
    assert (data_dir / "skills" / "morning-brief" / "SKILL.md").read_bytes() == skill_bytes
