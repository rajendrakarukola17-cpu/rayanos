"""File search, read, write, edit, move, and trash tools (extracted from tools/__init__.py).

Provides all file-system tools with path safety, TOCTOU protection, and
argument-bound approval. All names are re-exported from
``celina_pkg.tools.__init__`` for backward compatibility.
"""

import ast as _ast
import fnmatch
import os
import shutil
import subprocess
from pathlib import Path

from celina_pkg import (
    approval,
    command_runner,
    config,
    documents,
    state_ops,
)
from celina_pkg.tools.metadata import ApprovalCallback
from celina_pkg.tools.process import run_capture
from celina_pkg.tools.safety import (
    _CATASTROPHIC_SHELL_PATTERNS,
    _PROTECTED_PROCESSES,
    _SENSITIVE_FILENAMES,
    _SENSITIVE_PARTS,
    _SKIP_SEARCH_DIRS,
    _filter_rg_output,
    _is_cross_device,
    _is_sensitive_path,
    _is_within_home,
    _rg_sensitive_globs,
)
from celina_pkg.tools.shell import _build_bwrap_command, _can_use_bwrap

_MAX_EDIT_FILE_BYTES = 50 * 1024 * 1024  # 50 MB cap to prevent OOM on multi-GB files


def _resolve_search_base(directory: str) -> Path:
    """Resolve a search root using Celina's configured home directory.

    ``config.HOME`` can intentionally differ from the process ``HOME`` (for
    example in the isolated test harness and managed profiles).  Expanding
    ``~`` through ``Path.expanduser`` would then validate one directory while
    searching another, so the application default must use the configured
    root explicitly.
    """
    raw = str(directory)
    if raw == "~":
        return config.HOME.resolve()
    return Path(raw).expanduser().resolve()


def search_files(query: str, directory: str = "~", extension: str = "") -> str:
    """Ultra-fast file search inside $HOME (<50ms via fd-find/fd, with bounded os.walk fallback)."""
    needle = query.strip()
    ext = extension.strip().lstrip(".")
    if not needle and not ext:
        return "Please provide a filename query or extension."
    try:
        base = _resolve_search_base(directory)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(base) or not base.exists():
        return "Error: Search directory must exist inside your home folder."

    # Prefer Rust fd-find (0 MB idle RAM, blazing fast)
    fd_bin = shutil.which("fdfind") or shutil.which("fd")
    if fd_bin:
        cmd = [fd_bin, "--type", "f", "--max-results", "30", "--ignore-case"]
        if ext:
            cmd.extend(["--extension", ext])
        cmd.extend(["--", needle or ".", str(base)])
        res = run_capture(cmd, timeout=5)
        filtered = [ln for ln in res.splitlines() if ln and not _is_sensitive_path(Path(ln))]
        return "\n".join(filtered) if filtered else f"No files matching '{query}' found in {base}."

    # Portable Python fallback
    low_needle = needle.lower()
    low_ext = f".{ext.lower()}" if ext else ""
    matches: list[str] = []
    visited = 0
    for root, dirs, files in os.walk(base):
        visited += 1
        if visited > 3000:
            break
        dirs[:] = [d for d in dirs if d not in _SKIP_SEARCH_DIRS and not d.startswith(".")]
        for fname in files:
            low_f = fname.lower()
            if low_ext and not low_f.endswith(low_ext):
                continue
            if not low_needle or low_needle in low_f:
                full = Path(root) / fname
                if not _is_sensitive_path(full):
                    matches.append(str(full))
                    if len(matches) >= 30:
                        return "\n".join(matches) + "\n...(capped at 30 results)"
    return "\n".join(matches) if matches else f"No files matching '{query}' found in {base}."


def search_in_files(text: str, directory: str = "~") -> str:
    """Fast content grep across text/code files inside $HOME (uses ripgrep when installed)."""
    needle = text.strip()
    if not needle:
        return "Provide text to search for."
    try:
        base = _resolve_search_base(directory)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(base) or not base.exists():
        return "Error: Search directory must exist inside your home folder."

    if shutil.which("rg"):
        cmd = [
            "rg",
            "--no-heading",
            "--line-number",
            "--ignore-case",
        ]
        cmd.extend(_rg_sensitive_globs())
        cmd.extend(["--", needle, str(base)])
        res = run_capture(cmd, timeout=10)
        if not res:
            return f"No matches for '{text}' in {base}."
        return _filter_rg_output(res)
    # Portable Python fallback
    low_needle = needle.lower()
    matches: list[str] = []
    visited = 0
    for root, dirs, files in os.walk(base):
        visited += 1
        if visited > 3000:
            break
        dirs[:] = [d for d in dirs if d not in _SKIP_SEARCH_DIRS and not d.startswith(".")]
        for fname in files:
            full = Path(root) / fname
            if _is_sensitive_path(full):
                continue
            try:
                txt = full.read_text(encoding="utf-8", errors="ignore")
            except (OSError, UnicodeError):
                continue
            for i, line in enumerate(txt.splitlines(), 1):
                if low_needle in line.lower():
                    matches.append(f"{full}:{i}:{line[:120]}")
                    if len(matches) >= 30:
                        return "\n".join(matches) + "\n...(capped at 30 results)"
    return "\n".join(matches) if matches else f"No matches for '{text}' in {base}."


def read_file(path: str, max_chars: int = 3500) -> str:
    """Reads plain text or routes Office/PDF files through documents.read_document."""
    # Issue #40: pathlib raises ValueError("embedded null byte") from the
    # underlying os call, so a malformed argument escaped as an unhandled
    # exception while every other path refusal in this module returns a string
    # beginning "Error:". write_file already had this guard; the rest did not.
    if "\x00" in str(path):
        return "Error: Invalid path (contains a NUL byte)."
    try:
        target = Path(path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: Invalid path: {exc}"
    if target.suffix.lower() in {".docx", ".odt", ".xlsx", ".pptx", ".pdf"}:
        return documents.read_document(str(target), max_chars=max_chars)  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    if not _is_within_home(target):
        return "Error: Read access is limited to files inside your home directory."
    if _is_sensitive_path(target):
        return "Error: Access to sensitive credential/key files is blocked."
    if not target.is_file():
        return f"Error: File not found: {target}"
    try:
        cap = max(200, min(8000, int(max_chars)))
        text = target.read_text(encoding="utf-8", errors="replace")
        return text[:cap] + (f"\n...[truncated at {cap} chars]" if len(text) > cap else "")
    except Exception as exc:
        return f"Error reading file: {exc}"


def list_files(path: str, pattern: str = "*") -> str:
    """List directory contents inside $HOME with bounded results (ReAct explorer).

    Returns directory entries as 'name/' for directories, 'name' for files.
    Capped at 100 entries. Respects hard_blocked_paths and never_exposed_paths.
    """
    try:
        base = Path(path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(base):
        return "Error: Listing is limited to directories inside your home folder."
    if _is_sensitive_path(base):
        return "Error: Access to sensitive credential/key directories is blocked."
    if not base.is_dir():
        return f"Error: Not a directory: {base}"
    try:
        entries: list[str] = []
        count = 0
        for child in sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if _is_sensitive_path(child):
                continue
            if not fnmatch.fnmatch(child.name, pattern):
                continue
            prefix = "/" if child.is_dir() else ""
            entries.append(child.name + prefix)
            count += 1
            if count >= 100:
                entries.append("...[capped at 100 entries]")
                break
        if not entries:
            return f"No entries matching '{pattern}' in {base}."
        return "\n".join(entries)
    except Exception as exc:
        return f"Error listing directory: {exc}"


def read_function_signatures(file: str) -> str:
    """Extract function/class signatures from a Python file via AST (~5% of file size).

    Returns 'def name(args)' / 'class Name:' lines only — ideal for ReAct navigation
    without dumping the whole file. Respects hard_blocked_paths.
    """
    try:
        target = Path(file).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(target):
        return "Error: Access is limited to files inside your home directory."
    if _is_sensitive_path(target):
        return "Error: Access to sensitive credential/key files is blocked."
    if not target.is_file():
        return f"Error: File not found: {target}"
    if target.suffix.lower() != ".py":
        return "Error: Only .py files are supported for signature extraction."
    # Cap file size to prevent OOM on multi-GB files (P0 hardening, audit item 9).
    try:
        fsize = target.stat().st_size
    except OSError:
        return f"Error: Cannot stat file: {target}"
    if fsize > _MAX_EDIT_FILE_BYTES:
        return (
            f"Error: File too large for signature extraction ({fsize / 1024 / 1024:.1f} MB > "
            f"{_MAX_EDIT_FILE_BYTES / 1024 / 1024:.0f} MB cap)."
        )
    try:
        src = target.read_text(encoding="utf-8", errors="replace")
        tree = _ast.parse(src)
        lines: list[str] = []
        for node in tree.body:
            if isinstance(node, _ast.FunctionDef):
                args = ", ".join(a.arg for a in node.args.args)
                ret = (
                    f" -> {node.returns.id}"
                    if node.returns and isinstance(node.returns, _ast.Name)
                    else ""
                )
                lines.append(f"def {node.name}({args}){ret}")
            elif isinstance(node, _ast.ClassDef):
                bases = ", ".join(b.id if isinstance(b, _ast.Name) else str(b) for b in node.bases)
                lines.append(f"class {node.name}({bases})")
        if not lines:
            return f"No functions or classes found in {target.name}."
        return "\n".join(lines)
    except SyntaxError as exc:
        return f"Error parsing Python file: {exc}"
    except Exception as exc:
        return f"Error reading signatures: {exc}"


def read_lines(file: str, start: int = 1, end: int = 60) -> str:
    """Read a bounded slice of lines from a text file inside $HOME.

    Default 60 lines. Max 120 lines per call. Enforces hard_blocked_paths and
    never_exposed_paths. ReAct-friendly: never dumps whole files.
    """
    try:
        target = Path(file).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(target):
        return "Error: Read access is limited to files inside your home directory."
    if _is_sensitive_path(target):
        return "Error: Access to sensitive credential/key files is blocked."
    if not target.is_file():
        return f"Error: File not found: {target}"
    # Cap file size to prevent OOM on multi-GB files (P0 hardening, audit item 9).
    try:
        fsize = target.stat().st_size
    except OSError:
        return f"Error: Cannot stat file: {target}"
    if fsize > _MAX_EDIT_FILE_BYTES:
        return (
            f"Error: File too large for bounded line read ({fsize / 1024 / 1024:.1f} MB > "
            f"{_MAX_EDIT_FILE_BYTES / 1024 / 1024:.0f} MB cap). "
        )
    try:
        start = max(1, int(start))
        end = max(start, min(120, int(end)))
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        selected = lines[start - 1 : end]
        return "\n".join(f"{i + start - 1}:{line}" for i, line in enumerate(selected)) or "(empty)"
    except Exception as exc:
        return f"Error reading lines: {exc}"


def grep_code(pattern: str, path: str = "~", file_glob: str = "*.py") -> str:
    """Grep for a code pattern inside Python files under $HOME (uses ripgrep)."""
    try:
        base = _resolve_search_base(path)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(base) or not base.exists():
        return "Error: Search directory must exist inside your home folder."
    if shutil.which("rg"):
        cmd = [
            "rg",
            "--no-heading",
            "--line-number",
            "--type",
            "py",
            "--glob",
            file_glob,
            "--",
            pattern,
            str(base),
        ]
        res = run_capture(cmd, timeout=10)
        if not res:
            return f"No code matches for '{pattern}' in {base}."
        return _filter_rg_output(res)
    # Fallback: Python AST-based scan
    matches: list[str] = []
    count = 0
    for root, dirs, files in os.walk(base):
        if count >= 30:
            break
        dirs[:] = [d for d in dirs if d not in _SKIP_SEARCH_DIRS and not d.startswith(".")]
        for fname in files:
            if not fname.endswith(".py"):
                continue
            full = Path(root) / fname
            if _is_sensitive_path(full):
                continue
            try:
                txt = full.read_text(encoding="utf-8", errors="ignore")
            except (OSError, UnicodeError):
                continue
            for i, line in enumerate(txt.splitlines(), 1):
                if pattern in line:
                    matches.append(f"{full}:{i}:{line[:120]}")
                    count += 1
                    if count >= 30:
                        return "\n".join(matches) + "\n...(capped at 30 results)"
    return "\n".join(matches) if matches else f"No code matches for '{pattern}' in {base}."


def _validate_target_for_write(target: Path) -> str | None:
    """Re-validate a target path after filesystem mutations (TOCTOU defense).

    After mkdir/mkstemp, a symlinked parent could have been swapped to point
    outside home or to a sensitive location. Re-resolve and re-check before
    os.replace to close the TOCTOU window between resolve() and replace().
    Returns an error string if validation fails, None if OK.
    """
    # Re-resolve to catch any symlink swaps on the parent directory
    re_resolved = target.expanduser().resolve()
    if not _is_within_home(re_resolved):
        return f"Error: write target {re_resolved} is outside home directory (TOCTOU check)."
    if _is_sensitive_path(re_resolved) or re_resolved.name in {".bashrc", ".zshrc", ".profile"}:
        return f"Error: write target {re_resolved} is a sensitive path (TOCTOU check)."
    # Ensure we still write to the same resolved target we originally validated
    if re_resolved != target:
        return "Error: write target changed during operation (TOCTOU check)."
    return None


def _open_tmp_nosymlink(parent: Path, prefix: str) -> tuple[int, str]:
    """Open a temp file atomically with O_NOFOLLOW + O_EXCL on a verified dir fd.

    TOCTOU defense: opens the parent directory with O_NOFOLLOW (fail if symlink),
    then creates the temp file using that directory file descriptor with
    O_CREAT|O_EXCL|O_WRONLY so the file is atomically created inside the
    verified non-symlink directory. Falls back to tempfile.mkstemp if
    dir_fd operations are unavailable on this platform.

    Returns (fd, path).
    """
    import tempfile as _tempfile
    import uuid as _uuid

    parent_str = str(parent)
    try:
        # O_NOFOLLOW: fail if parent is a symlink; O_DIRECTORY: must be a dir
        dir_fd = os.open(parent_str, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except (OSError, NotImplementedError):
        # Platform doesn't support O_NOFOLLOW on directories; fall through
        dir_fd = None

    if dir_fd is not None:
        try:
            # Generate a unique temp name (relative to dir_fd).
            # O_CREAT|O_EXCL: atomically create, fail if already exists
            # (prevents symlink swap at the temp path between check and create).
            tmp_basename = f"{prefix}{_uuid.uuid4().hex}"
            fd = os.open(
                tmp_basename,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
                dir_fd=dir_fd,
            )
            os.close(dir_fd)
            tmp_name = os.path.join(parent_str, tmp_basename)
            return fd, tmp_name
        except (OSError, NotImplementedError):
            try:
                os.close(dir_fd)
            except OSError:
                pass
            # Fall through to mkstemp

    return _tempfile.mkstemp(prefix=prefix, dir=parent_str)


def _workspace_write_target(path: str) -> tuple[Path, Path]:
    """Resolve a trusted workspace and reject symlinked or escaped write targets.

    CELINA_WORKSPACE_DIR is trusted host configuration, not tool input. If it is
    absent, preserve the existing configured Celina HOME boundary.
    """
    configured = os.environ.get("CELINA_WORKSPACE_DIR")
    raw_root = config.HOME if configured is None else Path(configured).expanduser()
    if configured == "" or not raw_root.is_absolute():
        raise ValueError("workspace root must be an explicit absolute directory")
    if any(part.is_symlink() for part in (raw_root, *raw_root.parents)):
        raise ValueError("workspace root may not contain symlinks")
    root = raw_root.resolve()
    if not root.is_dir() or not root.is_relative_to(config.HOME.resolve()):
        raise ValueError("workspace root must be an existing directory inside home")
    raw_target = Path(path).expanduser()
    if not raw_target.is_absolute():
        raw_target = Path.cwd() / raw_target
    if any(part.is_symlink() for part in (raw_target, *raw_target.parents)):
        raise ValueError("write target may not contain symlinks")
    target = raw_target.resolve()
    if not target.is_relative_to(root):
        raise ValueError("write target is outside the allowed workspace")
    return target, root


def write_file(path: str, content: str, approval_cb: ApprovalCallback | None = None) -> str:
    try:
        target, workspace_root = _workspace_write_target(path)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: {exc}"
    if not _is_within_home(target):
        return "Error: Write target must be inside your home directory."
    if _is_sensitive_path(target):
        return "Error: Cannot write to sensitive credential/key paths."

    args = {"path": str(target), "content_len": len(content or "")}
    token, deny_err = approval.request_bound_approval(
        "write_file",
        args,
        approval_cb,
        title="Write File?",
        target=str(target),
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "write_file", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    aid = state_ops.get_undo_journal().record_before_mutation("write_file", target)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = _open_tmp_nosymlink(target.parent, ".celina_write_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content or "")
            os.replace(tmp_name, target)
            state_ops.get_undo_journal().finalize_mutation(aid, succeeded=True)
            return f"Wrote {len(content or '')} bytes to '{target}'."
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except Exception as exc:
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=False)
        return f"Error writing file: {exc}"


def edit_file(
    path: str,
    old_str: str,
    new_str: str,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Replace exact `old_str` with `new_str` inside a file inside $HOME."""
    try:
        target, _workspace_root = _workspace_write_target(path)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: {exc}"
    if not _is_within_home(target):
        return "Error: Edit target must be inside your home directory."
    if _is_sensitive_path(target):
        return "Error: Cannot edit sensitive credential/key files."
    if not target.is_file():
        return f"Error: File not found: {target}"
    try:
        fsize = target.stat().st_size
    except OSError:
        return f"Error: Cannot stat file: {target}"
    if fsize > _MAX_EDIT_FILE_BYTES:
        return (
            f"Error: File too large for edit ({fsize / 1024 / 1024:.1f} MB > "
            f"{_MAX_EDIT_FILE_BYTES / 1024 / 1024:.0f} MB cap). "
        )
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return f"Error reading file for edit: {exc}"
    if old_str not in text:
        return "Error: old_str not found in file."
    new_text = text.replace(old_str, new_str, 1)
    args = {"path": str(target), "old_len": len(old_str), "new_len": len(new_str)}
    token, deny_err = approval.request_bound_approval(
        "edit_file",
        args,
        approval_cb,
        title="Edit File?",
        target=str(target),
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "edit_file", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    aid = state_ops.get_undo_journal().record_before_mutation("edit_file", target)
    try:
        fd, tmp_name = _open_tmp_nosymlink(target.parent, ".celina_edit_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(new_text)
            os.replace(tmp_name, target)
            state_ops.get_undo_journal().finalize_mutation(aid, succeeded=True)
            return (
                f"Edited '{target}': replaced {len(old_str)} byte(s) with {len(new_str)} byte(s)."
            )
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except Exception as exc:
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=False)
        return f"Error editing file: {exc}"


def libreoffice_edit(
    path: str,
    operation: str,
    sheet: str | None = None,
    cell: str | None = None,
    value: str | None = None,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Edit Office documents via LibreOffice UNO with argument-bound approval."""
    try:
        target, _workspace_root = _workspace_write_target(path)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: {exc}"
    if not _is_within_home(target):
        return "Error: Edit target must be inside your home directory."
    if _is_sensitive_path(target):
        return "Error: Cannot edit sensitive credential/key files."
    if not target.is_file():
        return f"Error: File not found: {target}"

    from .. import libreoffice_uno

    return libreoffice_uno.edit_document(
        str(target),
        operation=operation,
        sheet=sheet,
        cell=cell,
        value=value,
        approval_cb=approval_cb,
    )


def move_file(
    src: str,
    dst: str,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Move a file inside $HOME with argument-bound approval and TOCTOU protection."""
    if "\x00" in str(src) or "\x00" in str(dst):
        return "Error: Invalid path (contains a NUL byte)."
    try:
        src_path = Path(src).expanduser().resolve()
        dst_path = Path(dst).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: Invalid path: {exc}"
    if not _is_within_home(src_path) or not src_path.exists():
        return f"Error: Source not found inside home directory: {src_path}"
    if not _is_within_home(dst_path):
        return "Error: Destination must be inside your home directory."
    if _is_sensitive_path(src_path) or _is_sensitive_path(dst_path):
        return "Error: Cannot move sensitive credential/key files."

    args = {"src": str(src_path), "dst": str(dst_path)}
    token, deny_err = approval.request_bound_approval(
        "move_file",
        args,
        approval_cb,
        title="Move File?",
        target=str(dst_path),
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "move_file", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    cross_device = _is_cross_device(src_path, dst_path)
    aid = state_ops.get_undo_journal().record_before_mutation("move_file", src_path)
    try:
        if cross_device:
            # Copy + delete for cross-device moves
            shutil.copy2(str(src_path), str(dst_path))
            src_path.unlink()
        else:
            src_path.replace(dst_path)
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=True)
        return f"Moved '{src_path.name}' to '{dst_path}'."
    except Exception as exc:
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=False)
        return f"Error moving file: {exc}"


def trash_file(path: str, approval_cb: ApprovalCallback | None = None) -> str:
    """Safely moves a file to Ubuntu Trash (recoverable) after argument-bound approval."""
    # Issue #40: unguarded resolve() -- see read_file.
    if "\x00" in str(path):
        return "Error: Invalid path (contains a NUL byte)."
    try:
        target = Path(path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: Invalid path: {exc}"
    if not _is_within_home(target) or not target.exists():
        return f"Error: Path not found inside home directory: {target}"
    if target == config.HOME.resolve() or _is_sensitive_path(target):
        return "Error: Cannot trash home root or sensitive directories."

    args = {"path": str(target)}
    token, deny_err = approval.request_bound_approval(
        "trash_file",
        args,
        approval_cb,
        title="Move File to Ubuntu Trash?",
        target=str(target),
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "trash_file", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    if shutil.which("gio"):
        # TOCTOU defense: re-validate target right before trash operation
        trash_err = _validate_target_for_write(target)
        if trash_err:
            return trash_err
        aid = state_ops.get_undo_journal().record_before_mutation("trash_file", target)
        res = command_runner.run_command(["gio", "trash", str(target)], timeout=5.0)
        if res.ok:
            state_ops.get_undo_journal().finalize_mutation(aid, succeeded=True)
            return f"Moved '{target.name}' to Trash (recoverable). [undo: {aid}]"
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=False)
        return f"Error: {getattr(res, 'error', None) or res.stderr}"
    return "Error: 'gio' utility not available for safe Trash deletion."


def close_application(app_name: str, approval_cb: ApprovalCallback | None = None) -> str:
    """Gracefully sends SIGTERM to a running user application after argument-bound approval."""
    proc = app_name.strip()
    if not proc or proc.lower() in _PROTECTED_PROCESSES:
        return f"Blocked: '{app_name}' is a protected system process."

    args = {"app_name": proc}
    token, deny_err = approval.request_bound_approval(
        "close_application",
        args,
        approval_cb,
        title="Approve Closing Application?",
        target=proc,
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "close_application", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    if not shutil.which("pkill"):
        return "Error: pkill not available."
    res = command_runner.run_command(
        ["pkill", "--", "-TERM", "-u", str(os.getuid()), "-i", "-x", proc], timeout=5.0
    )
    return (
        f"Sent close signal to '{proc}'."
        if res.ok
        else f"No running user process matching exact name '{proc}'."
    )


def compose_message(
    channel: str,
    recipient: str = "",
    text: str = "",
    subject: str = "",
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Wayland-safe messaging composer with exact argument-bound user approval."""
    ch = channel.lower().strip()
    args = {"channel": ch, "recipient": recipient, "subject": subject, "text": text}
    token, deny_err = approval.request_bound_approval(
        "compose_message",
        args,
        approval_cb,
        title="Approve Composing External Message?",
        target=f"{ch}:{recipient or 'clipboard'}",
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "compose_message", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    # Deliver via clipboard (no network, no external process)
    if shutil.which("wl-copy"):
        full = f"{subject}\n{text}".strip() if subject else text
        try:
            subprocess.run(["wl-copy"], input=full, text=True, timeout=3, check=False)  # noqa: S607  # wl-copy validated via shutil.which before execution
            return f"Message composed for {ch}:{recipient or 'clipboard'} — copied to clipboard."
        except Exception as exc:
            return f"Error copying to clipboard: {exc}"
    return f"Message composed for {ch}:{recipient} (wl-copy not available, message not delivered)."
