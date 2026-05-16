"""Filesystem MCP server (stdio) — read + write.

Exposes nine tools for inspecting and modifying files:
  read  — list_dir, stat_file, read_file, grep_file, tail_file
  write — write_file, append_file, make_dir, delete_path

Every tool calls `_resolve_allowed(path)`, which resolves the real path
(collapsing `..` and following symlinks) and verifies it sits inside an allowed
root, then uses the returned Path — never the raw input. Allowed roots are
fixed here, so all access (read AND write) stays confined to them.

Each tool prints a line to stderr so you can watch tool calls in the terminal.
stderr — NOT stdout — because stdout is the JSON-RPC pipe the MCP client reads.

Run standalone:  python MCP_Servers/filesystem_server.py
Run by an agent: MCPStdioTool(command=sys.executable, args=[<abs path to this file>])
"""

from __future__ import annotations

import logging
import re
import sys
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Annotated

from mcp.server.fastmcp import FastMCP

# Silence the MCP library's per-request INFO logger ("Processing request of
# type PingRequest / ListToolsRequest / ListPromptsRequest"). Real warnings
# and errors still get through.
logging.getLogger("mcp").setLevel(logging.WARNING)

mcp = FastMCP("filesystem")

# The only directories any tool may touch. Computed at import, not caller-supplied.
# `/var/log` for real system logs; `sample_files/` (next to multi_agent/) for demos.
_MULTI_AGENT = Path(__file__).resolve().parent.parent
ALLOWED_ROOTS = [
    Path("/var/log").resolve(),
    (_MULTI_AGENT / "sample_files").resolve(),
]

# Output caps — keep tool results bounded so a huge file can't blow up context.
MAX_READ_BYTES = 64 * 1024
MAX_TAIL_LINES = 1000
MAX_GREP_MATCHES = 200
MAX_DIR_ENTRIES = 500


def _resolve_allowed(path: str, *, must_exist: bool = True) -> Path:
    """Resolve `path` and verify it sits inside an allowed root.

    `must_exist=True`  (reads/deletes): the path must already exist.
    `must_exist=False` (creates/writes): the path may not exist yet, but it
    still has to resolve to a location inside an allowed root.

    Raises ValueError if the path is relative or escapes the allowed roots,
    FileNotFoundError if it doesn't exist and `must_exist=True`.
    """
    p = Path(path)
    if not p.is_absolute():
        raise ValueError("path must be absolute")
    real = p.resolve(strict=must_exist)  # realpath: collapses '..', follows symlinks
    for root in ALLOWED_ROOTS:
        if real == root or real.is_relative_to(root):
            return real
    raise ValueError(f"access denied: {path!r} is outside the allowed roots")


# ── read tools ───────────────────────────────────────────────────────────────


@mcp.tool()
def list_dir(
    path: Annotated[str, "Absolute path of the directory to list."],
) -> dict:
    """List the entries of a directory (name, is_dir, size).

    Capped at 500 entries; `truncated` is true if there were more.
    """
    print(f"[filesystem] list_dir: {path}", file=sys.stderr)
    try:
        real = _resolve_allowed(path)
        if not real.is_dir():
            return {"error": f"{path!r} is not a directory"}
        entries = []
        for child in sorted(real.iterdir()):
            if len(entries) >= MAX_DIR_ENTRIES:
                return {"path": str(real), "entries": entries, "truncated": True}
            st = child.stat()
            entries.append(
                {"name": child.name, "is_dir": child.is_dir(), "size": st.st_size}
            )
        return {"path": str(real), "entries": entries, "truncated": False}
    except (OSError, ValueError) as e:
        return {"error": str(e)}


@mcp.tool()
def stat_file(
    path: Annotated[str, "Absolute path of the file or directory to stat."],
) -> dict:
    """Return metadata for a file or directory: size, modified time, type, mode.

    Does not return any file content.
    """
    print(f"[filesystem] stat_file: {path}", file=sys.stderr)
    try:
        real = _resolve_allowed(path)
        st = real.stat()
        return {
            "path": str(real),
            "size": st.st_size,
            "modified": datetime.fromtimestamp(st.st_mtime).isoformat(),
            "is_dir": real.is_dir(),
            "mode": oct(st.st_mode & 0o777),
        }
    except (OSError, ValueError) as e:
        return {"error": str(e)}


@mcp.tool()
def read_file(
    path: Annotated[str, "Absolute path of the file to read."],
    max_bytes: Annotated[int, "Max bytes to read (hard cap 65536)."] = MAX_READ_BYTES,
) -> dict:
    """Read up to `max_bytes` of a file's content as UTF-8 text.

    `truncated` is true if the file is larger than what was read.
    """
    print(f"[filesystem] read_file: {path}", file=sys.stderr)
    try:
        real = _resolve_allowed(path)
        if real.is_dir():
            return {"error": f"{path!r} is a directory, not a file"}
        limit = min(max_bytes, MAX_READ_BYTES)
        data = real.read_bytes()
        chunk = data[:limit]
        return {
            "path": str(real),
            "content": chunk.decode("utf-8", errors="replace"),
            "bytes_read": len(chunk),
            "truncated": len(data) > len(chunk),
        }
    except (OSError, ValueError) as e:
        return {"error": str(e)}


@mcp.tool()
def grep_file(
    path: Annotated[str, "Absolute path of the file to search."],
    pattern: Annotated[str, "Regular expression to search for, line by line."],
    ignore_case: Annotated[bool, "Case-insensitive match."] = True,
    max_matches: Annotated[
        int, "Max matches to return (hard cap 200)."
    ] = MAX_GREP_MATCHES,
) -> dict:
    """Search a file line by line for a regex pattern.

    Returns matching lines with their line numbers; `truncated` is true if more
    matches existed than were returned.
    """
    print(f"[filesystem] grep_file: {path} pattern={pattern!r}", file=sys.stderr)
    try:
        real = _resolve_allowed(path)
        if real.is_dir():
            return {"error": f"{path!r} is a directory, not a file"}
        flags = re.IGNORECASE if ignore_case else 0
        regex = re.compile(pattern, flags)
        limit = min(max_matches, MAX_GREP_MATCHES)
        matches: list[dict] = []
        truncated = False
        with real.open("r", encoding="utf-8", errors="replace") as f:
            for line_no, line in enumerate(f, start=1):
                if regex.search(line):
                    if len(matches) >= limit:
                        truncated = True
                        break
                    matches.append({"line_no": line_no, "line": line.rstrip("\n")})
        return {
            "path": str(real),
            "matches": matches,
            "match_count": len(matches),
            "truncated": truncated,
        }
    except re.error as e:
        return {"error": f"invalid regex pattern: {e}"}
    except (OSError, ValueError) as e:
        return {"error": str(e)}


@mcp.tool()
def tail_file(
    path: Annotated[str, "Absolute path of the file to tail."],
    lines: Annotated[int, "Number of trailing lines to return (hard cap 1000)."] = 200,
) -> dict:
    """Return the last `lines` lines of a file."""
    print(f"[filesystem] tail_file: {path} lines={lines}", file=sys.stderr)
    try:
        real = _resolve_allowed(path)
        if real.is_dir():
            return {"error": f"{path!r} is a directory, not a file"}
        limit = min(lines, MAX_TAIL_LINES)
        with real.open("r", encoding="utf-8", errors="replace") as f:
            tail = deque(f, maxlen=limit)
        return {
            "path": str(real),
            "content": "".join(tail),
            "line_count": len(tail),
        }
    except (OSError, ValueError) as e:
        return {"error": str(e)}


# ── write tools ──────────────────────────────────────────────────────────────


@mcp.tool()
def write_file(
    path: Annotated[
        str, "Absolute path of the file to write (created or overwritten)."
    ],
    content: Annotated[str, "UTF-8 text content to write."],
) -> dict:
    """Create or overwrite a file with the given text content.

    The parent directory must already exist.
    """
    print(f"[filesystem] write_file: {path}", file=sys.stderr)
    try:
        real = _resolve_allowed(path, must_exist=False)
        if not real.parent.is_dir():
            return {"error": f"parent directory does not exist: {real.parent}"}
        if real.is_dir():
            return {"error": f"{path!r} is a directory, not a file"}
        written = real.write_text(content, encoding="utf-8")
        return {"path": str(real), "bytes_written": written, "overwritten": True}
    except (OSError, ValueError) as e:
        return {"error": str(e)}


@mcp.tool()
def append_file(
    path: Annotated[
        str, "Absolute path of the file to append to (created if missing)."
    ],
    content: Annotated[str, "UTF-8 text content to append."],
) -> dict:
    """Append text to a file, creating it if it does not exist.

    The parent directory must already exist.
    """
    print(f"[filesystem] append_file: {path}", file=sys.stderr)
    try:
        real = _resolve_allowed(path, must_exist=False)
        if not real.parent.is_dir():
            return {"error": f"parent directory does not exist: {real.parent}"}
        if real.is_dir():
            return {"error": f"{path!r} is a directory, not a file"}
        with real.open("a", encoding="utf-8") as f:
            written = f.write(content)
        return {"path": str(real), "bytes_appended": written}
    except (OSError, ValueError) as e:
        return {"error": str(e)}


@mcp.tool()
def make_dir(
    path: Annotated[str, "Absolute path of the directory to create."],
) -> dict:
    """Create a directory (and any missing parents). No-op if it already exists."""
    print(f"[filesystem] make_dir: {path}", file=sys.stderr)
    try:
        real = _resolve_allowed(path, must_exist=False)
        real.mkdir(parents=True, exist_ok=True)
        return {"path": str(real), "created": True}
    except (OSError, ValueError) as e:
        return {"error": str(e)}


@mcp.tool()
def delete_path(
    path: Annotated[str, "Absolute path of the file or empty directory to delete."],
) -> dict:
    """Delete a file, or an empty directory.

    Refuses to delete a non-empty directory (no recursive delete).
    """
    print(f"[filesystem] delete_path: {path}", file=sys.stderr)
    try:
        real = _resolve_allowed(path)
        if real.is_dir():
            try:
                real.rmdir()
            except OSError:
                return {"error": f"directory not empty: {real}"}
            return {"path": str(real), "deleted": "directory"}
        real.unlink()
        return {"path": str(real), "deleted": "file"}
    except (OSError, ValueError) as e:
        return {"error": str(e)}


if __name__ == "__main__":
    print("[filesystem] MCP server starting", file=sys.stderr)
    mcp.run()
