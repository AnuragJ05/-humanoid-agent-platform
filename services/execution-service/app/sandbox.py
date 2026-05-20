"""Sandboxed command execution.

Linux/macOS dev: subprocess with restricted env + per-session workspace +
optional setrlimit caps for CPU and memory.
Production: Firejail / gVisor / Docker-in-Docker with cap-drop=ALL,
no-new-privileges, read-only rootfs, network egress allow-list.

This module exposes a stable async API; the underlying mechanism is selected
by config. We ship the subprocess backend (safe defaults) and gate
everything behind a verified ExecutionTicket at the API layer.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator

try:
    from hap_shared.errors import ValidationError  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - test convenience
    class ValidationError(Exception):  # type: ignore[no-redef]
        """Local fallback when hap_shared isn't on the test path."""

        def __init__(self, message: str, details: dict | None = None) -> None:
            super().__init__(message)
            self.details = details or {}


@dataclass(slots=True)
class SandboxResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    workspace: str
    truncated: bool = False


# Hard-coded deny list as defense-in-depth — security-service is the primary
# gate but we never want a misclassified command to slip through here.
_DENYLIST_TOKENS = (
    "rm -rf /",
    "mkfs",
    ":>/dev/sda",
    "shutdown",
    "reboot",
    "halt",
    "init 0",
    "dd if=/dev/zero of=/dev/sda",
)


def _validate(command: str) -> None:
    lowered = command.strip().lower()
    if not lowered:
        raise ValidationError("Empty command")
    for tok in _DENYLIST_TOKENS:
        if tok in lowered:
            raise ValidationError(f"Command rejected by deny list: {tok}")


def _output_cap_bytes() -> int:
    try:
        return max(1024, int(os.getenv("HAP_EXEC_OUTPUT_MAX_BYTES", str(256 * 1024))))
    except ValueError:
        return 256 * 1024


def _max_cpu_seconds() -> int | None:
    raw = os.getenv("HAP_EXEC_RLIMIT_CPU_SECONDS")
    if not raw:
        return None
    try:
        v = int(raw)
        return v if v > 0 else None
    except ValueError:
        return None


def _max_address_space_mb() -> int | None:
    raw = os.getenv("HAP_EXEC_RLIMIT_MEMORY_MB")
    if not raw:
        return None
    try:
        v = int(raw)
        return v if v > 0 else None
    except ValueError:
        return None


def _preexec_resource_limits():
    """Return a `preexec_fn` that applies setrlimit caps on Linux/macOS.

    Returns None if no caps are configured or we're on Windows (where the
    helper would never be invoked).
    """
    if sys.platform == "win32":
        return None
    cpu = _max_cpu_seconds()
    mem_mb = _max_address_space_mb()
    if cpu is None and mem_mb is None:
        return None
    try:
        import resource  # type: ignore[import-not-found]
    except ImportError:
        return None

    def _apply():  # pragma: no cover - runs in the child
        if cpu is not None:
            try:
                resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
            except (ValueError, OSError):
                pass
        if mem_mb is not None:
            try:
                bytes_ = mem_mb * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_AS, (bytes_, bytes_))
            except (ValueError, OSError):
                pass

    return _apply


def _shell_argv(command: str) -> list[str]:
    """Run through ``/bin/sh -c`` on POSIX so missing binaries exit 127 (not FileNotFoundError).

    On Windows (local tests), keep ``shlex.split`` + direct exec — matches prior behavior.
    """
    if sys.platform == "win32":
        import shlex

        return shlex.split(command)
    return ["/bin/sh", "-c", command]


class Sandbox:
    def __init__(self, *, base_dir: str | None = None, timeout_seconds: int = 60) -> None:
        self._base = Path(base_dir or tempfile.gettempdir()) / "hap-sandboxes"
        self._base.mkdir(parents=True, exist_ok=True)
        self._timeout = timeout_seconds
        self._max_bytes = _output_cap_bytes()

    # ── workspace management ───────────────────────────────────────────
    def workspace_for(self, session_id: str) -> Path:
        path = self._base / session_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def cleanup(self, session_id: str) -> int:
        path = self._base / session_id
        if not path.exists():
            return 0
        shutil.rmtree(path, ignore_errors=True)
        return 1

    def list_workspaces(self) -> list[dict]:
        out: list[dict] = []
        if not self._base.exists():
            return out
        for child in sorted(self._base.iterdir()):
            if not child.is_dir():
                continue
            try:
                stat = child.stat()
                size = sum(p.stat().st_size for p in child.rglob("*") if p.is_file())
                out.append({
                    "session_id": child.name,
                    "size_bytes": size,
                    "modified_at": stat.st_mtime,
                    "path": str(child),
                })
            except OSError:
                continue
        return out

    def workspace_tree(self, session_id: str, *, max_entries: int = 500) -> list[dict]:
        path = self._base / session_id
        if not path.exists():
            return []
        out: list[dict] = []
        for entry in sorted(path.rglob("*")):
            try:
                rel = entry.relative_to(path)
            except ValueError:
                continue
            try:
                size = entry.stat().st_size if entry.is_file() else 0
            except OSError:
                size = 0
            out.append({
                "path": str(rel).replace(os.sep, "/"),
                "type": "dir" if entry.is_dir() else "file",
                "size_bytes": size,
            })
            if len(out) >= max_entries:
                break
        return out

    # ── execution ──────────────────────────────────────────────────────
    async def run(
        self,
        *,
        command: str,
        session_id: str,
        env: dict[str, str] | None = None,
        cwd_subpath: str | None = None,
    ) -> SandboxResult:
        _validate(command)
        ws = self.workspace_for(session_id)
        cwd = ws / cwd_subpath if cwd_subpath else ws
        cwd.mkdir(parents=True, exist_ok=True)

        safe_env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(ws),
            "LANG": "C.UTF-8",
            "HAP_SESSION_ID": session_id,
        }
        if env:
            safe_env.update({k: str(v) for k, v in env.items()})

        argv = _shell_argv(command)
        preexec = _preexec_resource_limits()

        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(cwd),
            env=safe_env,
            **({"preexec_fn": preexec} if preexec is not None else {}),
        )
        loop = asyncio.get_event_loop()
        start = loop.time()
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=self._timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return SandboxResult(
                exit_code=124,
                stdout="",
                stderr=f"timeout after {self._timeout}s",
                duration_ms=int((loop.time() - start) * 1000),
                workspace=str(ws),
            )

        out, truncated_out = _truncate(stdout_b, self._max_bytes)
        err, truncated_err = _truncate(stderr_b, self._max_bytes)
        return SandboxResult(
            exit_code=proc.returncode or 0,
            stdout=out,
            stderr=err,
            duration_ms=int((loop.time() - start) * 1000),
            workspace=str(ws),
            truncated=truncated_out or truncated_err,
        )

    async def run_stream(
        self,
        *,
        command: str,
        session_id: str,
        env: dict[str, str] | None = None,
        cwd_subpath: str | None = None,
    ) -> AsyncIterator[dict]:
        """Stream stdout/stderr line-by-line as `{"stream":"stdout"|"stderr","line":"..."}`.

        Ends with `{"type":"exit","exit_code":N,"duration_ms":M,"truncated":bool}`.
        """
        _validate(command)
        ws = self.workspace_for(session_id)
        cwd = ws / cwd_subpath if cwd_subpath else ws
        cwd.mkdir(parents=True, exist_ok=True)

        safe_env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(ws),
            "LANG": "C.UTF-8",
            "HAP_SESSION_ID": session_id,
        }
        if env:
            safe_env.update({k: str(v) for k, v in env.items()})

        argv = _shell_argv(command)
        preexec = _preexec_resource_limits()

        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(cwd),
            env=safe_env,
            **({"preexec_fn": preexec} if preexec is not None else {}),
        )
        start = asyncio.get_event_loop().time()
        out_bytes = 0
        truncated = False

        async def _pump(stream: asyncio.StreamReader, label: str):
            nonlocal out_bytes, truncated
            assert stream is not None
            while True:
                line = await stream.readline()
                if not line:
                    return
                if out_bytes + len(line) > self._max_bytes:
                    truncated = True
                    # Drain silently to keep the child unblocked.
                    while await stream.readline():
                        pass
                    return
                out_bytes += len(line)
                yield {"stream": label, "line": line.decode("utf-8", errors="replace").rstrip("\n")}

        # Merge two async generators into one stream.
        queue: asyncio.Queue[dict | None] = asyncio.Queue()

        async def _consume(gen, label: str):
            async for item in _pump(gen, label):
                await queue.put(item)
            await queue.put({"_done": label})

        tasks = [
            asyncio.create_task(_consume(proc.stdout, "stdout")),
            asyncio.create_task(_consume(proc.stderr, "stderr")),
        ]

        done_count = 0
        try:
            while done_count < 2:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=self._timeout)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
                    yield {"type": "exit", "exit_code": 124, "duration_ms": int((asyncio.get_event_loop().time() - start) * 1000), "truncated": truncated}
                    for t in tasks:
                        t.cancel()
                    return
                if item is None:
                    continue
                if "_done" in item:
                    done_count += 1
                    continue
                yield item
            await proc.wait()
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()

        yield {
            "type": "exit",
            "exit_code": proc.returncode or 0,
            "duration_ms": int((asyncio.get_event_loop().time() - start) * 1000),
            "truncated": truncated,
        }


def _truncate(buf: bytes, limit: int) -> tuple[str, bool]:
    if len(buf) <= limit:
        return buf.decode("utf-8", errors="replace"), False
    head = buf[:limit].decode("utf-8", errors="replace")
    return head + f"\n[... truncated {len(buf) - limit} bytes ...]", True


__all__ = ["Sandbox", "SandboxResult"]
