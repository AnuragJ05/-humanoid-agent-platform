"""execution:git.* handlers via GitPython.

Read actions
    action="status"        repo status (porcelain)
    action="log"           recent commits (limit, ref?)
    action="diff"          working-tree diff (path?, ref?)
    action="show"          show a single commit
    action="ls"             list tracked files
    action="branches"       branch list

Write actions  (capability execution:git.write:non-main)
    action="checkout_branch"  create + switch to a feature branch (forbids main/master/release/*)
    action="commit"           commit -am style with a message
    action="push"             push current branch to origin (still rejects main/master)

Repos live in the per-session workspace. If `args.repo_path` is provided we
operate inside that subdirectory; otherwise the workspace root.

GitPython is sync — we offload to a thread to keep the FastAPI loop free.
"""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from typing import Any

from app.handlers.base import HandlerContext, HandlerResult

_FORBIDDEN_BRANCH_RE = re.compile(r"^(main|master|release/.*|hotfix/.*)$", re.IGNORECASE)


def _resolve_repo_path(ctx: HandlerContext, args: dict[str, Any]) -> Path:
    base = ctx.sandbox.workspace_for(ctx.session_id)
    sub = args.get("repo_path") or args.get("path") or "."
    return (base / sub).resolve()


def _open_repo(path: Path):
    from git import Repo  # type: ignore[import-not-found]

    return Repo(str(path), search_parent_directories=True)


def _maybe_init(path: Path):
    """Init the repo if the path is empty (so demos work without a clone)."""
    from git import Repo  # type: ignore[import-not-found]

    path.mkdir(parents=True, exist_ok=True)
    git_dir = path / ".git"
    if git_dir.exists():
        return Repo(str(path))
    return Repo.init(str(path), initial_branch="main")


# ── Read ───────────────────────────────────────────────────────────────────
class GitReadHandler:
    capability = "execution:git.read"
    requires_ticket = False

    async def run(self, args: dict[str, Any], ctx: HandlerContext) -> HandlerResult:
        action = str(args.get("action") or "status")
        path = _resolve_repo_path(ctx, args)
        start = time.perf_counter()

        try:
            repo = await asyncio.to_thread(_maybe_init, path)
        except Exception as exc:
            return HandlerResult(ok=False, detail=f"open repo failed: {exc}")

        try:
            if action == "status":
                data = await asyncio.to_thread(_status, repo)
            elif action == "log":
                limit = int(args.get("limit", 20))
                ref = args.get("ref")
                data = await asyncio.to_thread(_log, repo, limit, ref)
            elif action == "diff":
                path_in_repo = args.get("path") or None
                ref = args.get("ref") or "HEAD"
                data = await asyncio.to_thread(_diff, repo, path_in_repo, ref)
            elif action == "show":
                commit = str(args.get("commit") or "HEAD")
                data = await asyncio.to_thread(_show, repo, commit)
            elif action == "ls":
                data = await asyncio.to_thread(_ls, repo)
            elif action == "branches":
                data = await asyncio.to_thread(_branches, repo)
            else:
                return HandlerResult(ok=False, detail=f"unknown git read action: {action}")
        except Exception as exc:
            return HandlerResult(ok=False, detail=f"git error: {exc}")

        return HandlerResult(
            ok=True,
            duration_ms=int((time.perf_counter() - start) * 1000),
            detail=f"git {action}",
            data={"action": action, "repo": str(path), **data},
        )


def _status(repo) -> dict[str, Any]:
    porcelain = repo.git.status("--porcelain", "-b").splitlines()
    return {
        "branch": repo.active_branch.name if not repo.head.is_detached else "(detached)",
        "is_dirty": repo.is_dirty(untracked_files=True),
        "untracked": list(repo.untracked_files),
        "lines": porcelain,
    }


def _log(repo, limit: int, ref: str | None) -> dict[str, Any]:
    args = ["--max-count", str(max(1, min(limit, 200))), "--pretty=%H%x09%an%x09%ae%x09%s"]
    if ref:
        args.append(ref)
    out = repo.git.log(*args)
    commits = []
    for line in out.splitlines():
        parts = line.split("\t", 3)
        if len(parts) == 4:
            commits.append({"hash": parts[0], "author": parts[1], "email": parts[2], "subject": parts[3]})
    return {"commits": commits}


def _diff(repo, path_in_repo: str | None, ref: str) -> dict[str, Any]:
    args = [ref]
    if path_in_repo:
        args += ["--", path_in_repo]
    diff = repo.git.diff(*args)
    return {"diff": diff[: 64 * 1024]}


def _show(repo, commit: str) -> dict[str, Any]:
    out = repo.git.show("--stat", commit)
    return {"show": out[: 32 * 1024]}


def _ls(repo) -> dict[str, Any]:
    files = repo.git.ls_files().splitlines()
    return {"files": files[:1000], "count": len(files)}


def _branches(repo) -> dict[str, Any]:
    return {
        "current": repo.active_branch.name if not repo.head.is_detached else None,
        "branches": [h.name for h in repo.heads],
    }


# ── Write (non-main only) ──────────────────────────────────────────────────
class GitWriteHandler:
    capability = "execution:git.write:non-main"
    aliases: tuple[str, ...] = ("execution:git.write",)
    requires_ticket = True

    async def run(self, args: dict[str, Any], ctx: HandlerContext) -> HandlerResult:
        action = str(args.get("action") or "")
        path = _resolve_repo_path(ctx, args)
        start = time.perf_counter()

        try:
            repo = await asyncio.to_thread(_maybe_init, path)
        except Exception as exc:
            return HandlerResult(ok=False, detail=f"open repo failed: {exc}")

        # Hard guard — we never push to or modify protected branches even with
        # a valid ticket. The capability id encodes that promise; this is
        # belt-and-braces.
        current = "(detached)" if repo.head.is_detached else repo.active_branch.name
        target = str(args.get("branch") or current)
        if _FORBIDDEN_BRANCH_RE.match(target):
            return HandlerResult(
                ok=False,
                detail=f"branch '{target}' is protected; use a feature branch",
            )

        try:
            if action == "checkout_branch":
                data = await asyncio.to_thread(_checkout_branch, repo, target, ctx.dry_run)
            elif action == "commit":
                message = str(args.get("message") or "agent commit")
                add_paths = args.get("add") or ["."]
                if not isinstance(add_paths, list):
                    add_paths = [str(add_paths)]
                data = await asyncio.to_thread(_commit, repo, add_paths, message, ctx.dry_run)
            elif action == "push":
                remote = str(args.get("remote") or "origin")
                data = await asyncio.to_thread(_push, repo, remote, target, ctx.dry_run)
            else:
                return HandlerResult(ok=False, detail=f"unknown git write action: {action}")
        except Exception as exc:
            return HandlerResult(ok=False, detail=f"git error: {exc}")

        return HandlerResult(
            ok=True,
            duration_ms=int((time.perf_counter() - start) * 1000),
            detail=f"git {action}{' (dry-run)' if ctx.dry_run else ''}",
            data={"action": action, "branch": target, "dry_run": ctx.dry_run, **data},
        )


def _checkout_branch(repo, branch: str, dry_run: bool) -> dict[str, Any]:
    if dry_run:
        return {"would_create": branch}
    if branch in [h.name for h in repo.heads]:
        repo.git.checkout(branch)
    else:
        repo.git.checkout("-b", branch)
    return {"created_or_switched_to": branch}


def _commit(repo, add_paths: list[str], message: str, dry_run: bool) -> dict[str, Any]:
    if dry_run:
        return {"would_add": add_paths, "would_message": message}
    repo.index.add(add_paths)
    if not repo.index.diff("HEAD") and not repo.untracked_files:
        return {"nothing_to_commit": True}
    commit = repo.index.commit(message)
    return {"sha": commit.hexsha, "message": message}


def _push(repo, remote: str, branch: str, dry_run: bool) -> dict[str, Any]:
    if remote not in [r.name for r in repo.remotes]:
        return {"no_remote": remote}
    if dry_run:
        return {"would_push_to": f"{remote}/{branch}"}
    info = repo.remotes[remote].push(branch)
    return {"pushed": [str(i.summary) for i in info]}


__all__ = ["GitReadHandler", "GitWriteHandler"]
