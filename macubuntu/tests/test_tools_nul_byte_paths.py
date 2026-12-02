"""Issue #40: a path containing a NUL byte must return a structured Error.

`pathlib` refuses a NUL byte in a path component by raising `ValueError:
embedded null byte` from the underlying `os` call. Any tool that calls
`.resolve()` on caller-supplied input without catching it turns a malformed
argument into an unhandled exception, which in the tool layer means the
rejection contract is broken: every other path-validation refusal in
`celina_pkg.tools` returns a string beginning "Error:", not a traceback.

The issue named `read_file`. The same defect was present in `list_files` and
`edit_file`; `write_file` already had the guard, which is what the fix mirrors.
"""

import pytest

from celina_pkg import config, tools

NUL_PATH = "/tmp/a\x00b"
NUL_DIR = "/tmp/a\x00b"


def _assert_structured_error(result, tool: str):
    assert isinstance(result, str), f"{tool} returned {type(result).__name__}, not str"
    assert result.startswith("Error"), f"{tool} returned {result[:80]!r}, expected 'Error: ...'"


@pytest.mark.parametrize("nul", ["\x00", "a\x00b", "/tmp/x\x00", "\x00/tmp/x"])
def test_read_file_nul_byte_returns_error(nul):
    _assert_structured_error(tools.read_file(nul), "read_file")


def test_list_files_nul_byte_returns_error():
    _assert_structured_error(tools.list_files(NUL_DIR), "list_files")


def test_edit_file_nul_byte_returns_error():
    _assert_structured_error(tools.edit_file(NUL_PATH, "a", "b"), "edit_file")


def test_write_file_nul_byte_returns_error():
    _assert_structured_error(tools.write_file(NUL_PATH, "x"), "write_file")


def test_search_files_nul_byte_returns_error():
    # The NUL must be in `directory`, not `query`: passing it as the query is a
    # legitimate (fruitless) filename search and returns a normal no-match line.
    _assert_structured_error(tools.search_files("needle", directory=NUL_DIR), "search_files")


def test_read_function_signatures_nul_byte_returns_error():
    """Found while fixing #40: same defect, a tool the issue did not name."""
    _assert_structured_error(tools.read_function_signatures(NUL_PATH), "read_function_signatures")


def test_read_lines_nul_byte_returns_error():
    """Found while fixing #40: same defect, a tool the issue did not name."""
    _assert_structured_error(tools.read_lines(NUL_PATH), "read_lines")


def test_move_file_nul_byte_in_either_argument_returns_error():
    """move_file resolves *two* paths, so a NUL in either one escaped unguarded.

    Parametrised over both arguments: guarding only `src` would leave the same
    crash reachable by passing the bad path as the destination.
    """
    for label, call in (
        ("src", lambda: tools.move_file(NUL_PATH, "/tmp/fine.txt")),
        ("dst", lambda: tools.move_file("/tmp/fine.txt", NUL_PATH)),
    ):
        _assert_structured_error(call(), f"move_file({label})")


def test_trash_file_nul_byte_returns_error():
    """trash_file is reachable from the model too; it used a bare resolve()."""
    _assert_structured_error(tools.trash_file(NUL_PATH, approval_cb=lambda *a: True), "trash_file")


def test_every_nul_path_tool_returns_error_not_an_exception():
    """The regression net for the whole class, not one call at a time.

    #40 was filed against read_file. The defect was in the pattern -- a bare
    Path(...).resolve() on caller input -- so this walks every path-taking tool
    and asserts none of them can raise. A new tool that copies the pattern fails
    here even though nobody remembered to add a case for it.
    """
    calls = {
        "read_file": lambda: tools.read_file(NUL_PATH),
        "write_file": lambda: tools.write_file(NUL_PATH, "x"),
        "edit_file": lambda: tools.edit_file(NUL_PATH, "a", "b"),
        "list_files": lambda: tools.list_files(NUL_DIR),
        "move_file": lambda: tools.move_file(NUL_PATH, "/tmp/fine.txt"),
        "trash_file": lambda: tools.trash_file(NUL_PATH, approval_cb=lambda *a: True),
        "read_lines": lambda: tools.read_lines(NUL_PATH),
        "read_function_signatures": lambda: tools.read_function_signatures(NUL_PATH),
        "search_files": lambda: tools.search_files("needle", directory=NUL_DIR),
    }
    for name, call in calls.items():
        _assert_structured_error(call(), name)


def test_read_document_style_paths_nul_byte_returns_error():
    """The Office/PDF branch must not bypass the guard."""
    _assert_structured_error(tools.read_file("/tmp/a\x00b.docx"), "read_file(.docx)")


def test_error_names_the_problem():
    """An opaque 'Error:' would pass the tests above while telling the caller
    nothing about what was wrong with their input."""
    result = tools.read_file(NUL_PATH)
    assert "null" in result.lower() or "nul" in result.lower(), result


class TestOrdinaryPathsAreUnaffected:
    """The guard must not change behaviour for valid paths."""

    def test_read_file_missing_file_still_says_not_found(self, tmp_path, monkeypatch):
        # config.HOME is resolved once at import, so the boundary is patched on
        # the module attribute -- setting $HOME after import changes nothing.
        monkeypatch.setattr(config, "HOME", tmp_path)
        result = tools.read_file(str(tmp_path / "nope.txt"))
        assert result.startswith("Error"), result
        assert "not found" in result.lower()

    def test_read_file_reads_a_real_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "HOME", tmp_path)
        f = tmp_path / "hello.txt"
        f.write_text("hello world")
        assert tools.read_file(str(f)) == "hello world"

    def test_list_files_lists_a_real_dir(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "HOME", tmp_path)
        (tmp_path / "one.txt").write_text("x")
        result = tools.list_files(str(tmp_path))
        assert "one.txt" in result

    def test_read_file_respects_home_boundary(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "HOME", tmp_path)
        outside = tmp_path.parent / "outside_secret.txt"
        outside.write_text("secret")
        result = tools.read_file(str(outside))
        assert result.startswith("Error"), result
        assert "limited" in result.lower() or "home" in result.lower()
