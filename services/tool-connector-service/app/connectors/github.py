"""GitHub connector — uses PyGithub if `GITHUB_TOKEN` is set, otherwise mock.

Read actions are auto-approvable. Write actions (create_pr, merge_pr,
dispatch_workflow, create_issue) are gated by `connector:github.write` and
must be approved by a human in `assisted` and `manual` modes.
"""

from __future__ import annotations

from collections import deque
from typing import Any

from app.env_resolve import getenv_for_connector
from app.registry import ActionSpec, ExecCtx


_READ = "connector:github.read"
_WRITE = "connector:github.write"


class GitHubConnector:
    name = "github"
    capabilities = (_READ, _WRITE)

    def __init__(self) -> None:
        self._token_cache: str | None = None
        self._gh = None

    def _github(self):
        tok = getenv_for_connector("github", "GITHUB_TOKEN")
        if tok != self._token_cache:
            self._token_cache = tok
            self._gh = None
            if tok:
                try:
                    from github import Github  # type: ignore[import-not-found]

                    self._gh = Github(tok)
                except Exception:
                    self._gh = None
        return self._gh

    @property
    def live(self) -> bool:
        return self._github() is not None

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec(
                name="list_my_repos",
                description="List repositories visible to the configured GitHub token",
                capability=_READ,
                args_schema={"limit": {"type": "integer", "required": False, "default": 40}},
            ),
            ActionSpec(name="list_prs",     description="List open PRs in a repo",       capability=_READ,
                       args_schema={"repo": {"type": "string", "required": True}}),
            ActionSpec(name="get_pr",       description="Fetch a PR with files",         capability=_READ,
                       args_schema={"repo": {"type": "string", "required": True},
                                    "number": {"type": "integer", "required": True}}),
            ActionSpec(name="comment_pr",   description="Add a comment to a PR",         capability=_WRITE,
                       args_schema={"repo": {"type": "string", "required": True},
                                    "number": {"type": "integer", "required": True},
                                    "comment": {"type": "string", "required": True}}),
            ActionSpec(name="create_pr",    description="Open a new pull request",       capability=_WRITE,
                       args_schema={"repo": {"type": "string", "required": True},
                                    "title": {"type": "string", "required": True},
                                    "head": {"type": "string", "required": True},
                                    "base": {"type": "string", "required": True},
                                    "body": {"type": "string", "required": False},
                                    "draft": {"type": "boolean", "required": False}}),
            ActionSpec(name="merge_pr",     description="Merge a pull request",          capability=_WRITE,
                       args_schema={"repo": {"type": "string", "required": True},
                                    "number": {"type": "integer", "required": True},
                                    "method": {"type": "string", "required": False, "enum": ["merge", "squash", "rebase"]}}),
            ActionSpec(name="dispatch_workflow", description="Trigger a workflow_dispatch run", capability=_WRITE,
                       args_schema={"repo": {"type": "string", "required": True},
                                    "workflow": {"type": "string", "required": True},
                                    "ref": {"type": "string", "required": True},
                                    "inputs": {"type": "object", "required": False}}),
            ActionSpec(name="list_issues",  description="List open issues",              capability=_READ,
                       args_schema={"repo": {"type": "string", "required": True}}),
            ActionSpec(name="create_issue", description="Create an issue",               capability=_WRITE,
                       args_schema={"repo": {"type": "string", "required": True},
                                    "title": {"type": "string", "required": True},
                                    "body": {"type": "string", "required": False}}),
            ActionSpec(
                name="repo_architecture_scan",
                description=(
                    "Fetch repo metadata + README + shallow tree via GitHub API — "
                    "returns a single text outline for architecture summaries"
                ),
                capability=_READ,
                args_schema={
                    "repo": {"type": "string", "required": True},
                    "max_tree_entries": {"type": "integer", "required": False, "default": 160},
                    "max_depth": {"type": "integer", "required": False, "default": 3},
                    "max_readme_chars": {"type": "integer", "required": False, "default": 14000},
                },
            ),
        ]

    async def execute(self, action: str, args: dict, ctx: ExecCtx) -> dict[str, Any]:
        repo = args.get("repo") or "octocat/Hello-World"

        if action == "repo_architecture_scan":
            return self._repo_architecture_scan(args)

        if action == "list_my_repos":
            limit = min(max(int(args.get("limit") or 40), 1), 100)
            if self.live:
                try:
                    gh = self._github()
                    assert gh is not None
                    user = gh.get_user()
                    out = []
                    for i, r in enumerate(user.get_repos()):
                        if i >= limit:
                            break
                        out.append(
                            {
                                "full_name": r.full_name,
                                "private": r.private,
                                "description": (r.description or "")[:240],
                                "html_url": r.html_url,
                                "default_branch": r.default_branch,
                            }
                        )
                    return {"live": True, "repos": out, "count": len(out)}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), **_mock_my_repos()}
            return {"live": False, "mock": True, **_mock_my_repos()}

        if action == "list_prs":
            if self.live:
                try:
                    repo_obj = self._github().get_repo(repo)  # type: ignore[union-attr]
                    return {
                        "live": True,
                        "repo": repo,
                        "prs": [
                            {"number": pr.number, "title": pr.title, "user": pr.user.login, "state": pr.state}
                            for pr in repo_obj.get_pulls(state="open")[:20]
                        ],
                    }
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), **_mock_prs(repo)}
            return {"live": False, "mock": True, **_mock_prs(repo)}

        if action == "get_pr":
            num = int(args.get("number", 1))
            if self.live:
                try:
                    repo_obj = self._github().get_repo(repo)  # type: ignore[union-attr]
                    pr = repo_obj.get_pull(num)
                    return {
                        "live": True,
                        "repo": repo,
                        "number": pr.number,
                        "title": pr.title,
                        "body": pr.body,
                        "files": [{"filename": f.filename, "additions": f.additions, "deletions": f.deletions} for f in pr.get_files()],
                    }
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), **_mock_pr(repo, num)}
            return {"live": False, "mock": True, **_mock_pr(repo, num)}

        if action == "comment_pr":
            num = int(args.get("number", 1))
            comment = args.get("comment", "Reviewed by HAP.")
            if self.live:
                try:
                    repo_obj = self._github().get_repo(repo)  # type: ignore[union-attr]
                    repo_obj.get_issue(num).create_comment(comment)
                    return {"live": True, "ok": True, "repo": repo, "number": num}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), "repo": repo, "number": num, "comment": comment}
            return {"live": False, "mock": True, "ok": True, "repo": repo, "number": num, "comment": comment}

        if action == "create_pr":
            title = args.get("title", "(no title)")
            head = args.get("head", "feature/hap-bot")
            base = args.get("base", "main")
            body = args.get("body", "")
            draft = bool(args.get("draft", False))
            if self.live:
                try:
                    repo_obj = self._github().get_repo(repo)  # type: ignore[union-attr]
                    pr = repo_obj.create_pull(title=title, body=body, head=head, base=base, draft=draft)
                    return {"live": True, "ok": True, "repo": repo, "number": pr.number, "url": pr.html_url}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc),
                            "repo": repo, "title": title, "head": head, "base": base}
            return {"live": False, "mock": True, "ok": True, "repo": repo, "number": 9999,
                    "title": title, "head": head, "base": base,
                    "url": f"https://github.com/{repo}/pull/9999"}

        if action == "merge_pr":
            num = int(args.get("number", 1))
            method = (args.get("method") or "squash").lower()
            if method not in {"merge", "squash", "rebase"}:
                return {"error": "invalid_merge_method", "method": method}
            if self.live:
                try:
                    repo_obj = self._github().get_repo(repo)  # type: ignore[union-attr]
                    pr = repo_obj.get_pull(num)
                    res = pr.merge(merge_method=method)
                    return {"live": True, "ok": True, "repo": repo, "number": num, "merged": getattr(res, "merged", True)}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), "repo": repo, "number": num, "method": method}
            return {"live": False, "mock": True, "ok": True, "repo": repo, "number": num, "method": method, "merged": True}

        if action == "dispatch_workflow":
            workflow = args.get("workflow", "ci.yml")
            ref = args.get("ref", "main")
            inputs = args.get("inputs", {}) or {}
            if self.live:
                try:
                    repo_obj = self._github().get_repo(repo)  # type: ignore[union-attr]
                    wf = repo_obj.get_workflow(workflow)
                    ok = wf.create_dispatch(ref=ref, inputs=inputs)
                    return {"live": True, "ok": bool(ok), "repo": repo, "workflow": workflow, "ref": ref}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc),
                            "repo": repo, "workflow": workflow, "ref": ref, "inputs": inputs}
            return {"live": False, "mock": True, "ok": True,
                    "repo": repo, "workflow": workflow, "ref": ref, "inputs": inputs}

        if action == "list_issues":
            if self.live:
                try:
                    repo_obj = self._github().get_repo(repo)  # type: ignore[union-attr]
                    return {
                        "live": True,
                        "repo": repo,
                        "issues": [
                            {"number": i.number, "title": i.title, "user": i.user.login, "state": i.state}
                            for i in repo_obj.get_issues(state="open")[:20]
                            if i.pull_request is None
                        ],
                    }
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), **_mock_issues(repo)}
            return {"live": False, "mock": True, **_mock_issues(repo)}

        if action == "create_issue":
            title = args.get("title", "(no title)")
            body = args.get("body", "")
            if self.live:
                try:
                    repo_obj = self._github().get_repo(repo)  # type: ignore[union-attr]
                    issue = repo_obj.create_issue(title=title, body=body)
                    return {"live": True, "ok": True, "repo": repo, "number": issue.number, "url": issue.html_url}
                except Exception as exc:
                    return {"live": False, "mock": True, "error": str(exc), "repo": repo, "title": title}
            return {"live": False, "mock": True, "ok": True, "repo": repo, "number": 8000, "title": title,
                    "url": f"https://github.com/{repo}/issues/8000"}

        return {"connector": "github", "action": action, "args": args, "stub": True}

    def _repo_architecture_scan(self, args: dict[str, Any]) -> dict[str, Any]:
        """README + metadata + breadth-first tree (Contents API) as one outline string."""
        repo_name = str(args.get("repo") or "").strip()
        if not repo_name or "/" not in repo_name:
            return {
                "live": bool(self.live),
                "mock": not self.live,
                "error": "invalid_repo",
                "hint": "Pass full name as owner/repo (e.g. openxjarvis/openclaw-python).",
            }
        max_tree = min(max(int(args.get("max_tree_entries") or 160), 20), 400)
        max_depth = min(max(int(args.get("max_depth") or 3), 1), 6)
        max_readme = min(max(int(args.get("max_readme_chars") or 14000), 2000), 100_000)

        if not self.live:
            return {"live": False, "mock": True, **_mock_architecture_scan(repo_name)}

        try:
            gh = self._github()
            assert gh is not None
            r, resolved_full, tried = _resolve_repo_for_architecture_scan(gh, repo_name)
            outline_parts: list[str] = [
                f"Repository: {r.full_name}",
                f"Description: {r.description or '(none)'}",
                f"Default branch: {r.default_branch}",
                f"Homepage: {r.homepage or '(none)'}",
                f"Primary language: {r.language or '(unknown)'}",
                f"URL: {r.html_url}",
            ]
            readme_block = ""
            try:
                rm = r.get_readme()
                raw = rm.decoded_content
                if isinstance(raw, bytes):
                    text = raw.decode("utf-8", errors="replace")
                else:
                    text = str(raw)
                readme_block = text[:max_readme]
                if len(text) > max_readme:
                    readme_block += "\n\n[README truncated …]"
            except Exception as exc:  # pragma: no cover - network
                readme_block = f"(README not available: {exc})"

            tree_rows = _github_bfs_tree(r, max_entries=max_tree, max_depth=max_depth)
            tree_txt = "\n".join(f"  [{row['type'][0]}] {row['path']}" for row in tree_rows)
            if len(tree_rows) >= max_tree:
                tree_txt += f"\n  … [{max_tree}+ paths; increase max_tree_entries or narrow via API]"

            outline = (
                "\n".join(outline_parts)
                + "\n\n--- README ---\n"
                + readme_block
                + "\n\n--- Repository tree (shallow scan) ---\n"
                + (tree_txt or "  (empty or no access)")
            )
            out: dict[str, Any] = {
                "live": True,
                "mock": False,
                "repo": r.full_name,
                "outline": outline,
                "tree_entry_count": len(tree_rows),
                "requested_repo": repo_name,
                "candidates_tried": tried,
            }
            if resolved_full.lower() != repo_name.lower():
                out["resolved_from"] = repo_name
            return out
        except Exception as exc:
            return {
                "live": True,
                "mock": False,
                "ok": False,
                "error": str(exc),
                "requested_repo": repo_name,
                "outline": "",
                "hint": (
                    "If this was a private repo, ensure the token can read it and pass `owner/repo` "
                    "(personal or org), e.g. `yourlogin/TranslatePPT` or `yourorg/TranslatePPT`, "
                    "or a full github.com URL — instead of relying on Name/Name guesses from natural language."
                ),
            }


def _resolve_repo_for_architecture_scan(gh: Any, repo_name: str) -> tuple[Any, str, list[str]]:
    """Resolve ``owner/repo`` for ``get_repo``, including ``Foo/Foo`` → user or org heuristics."""
    tried: list[str] = []
    parts = repo_name.split("/", 1)
    if len(parts) != 2:
        raise ValueError("repo must be owner/name")
    owner, short = parts[0].strip(), parts[1].strip()
    if not owner or not short:
        raise ValueError("empty owner or name")
    candidates: list[str] = [f"{owner}/{short}"]
    # Planner/chat often guess ``ProjectName/ProjectName`` from "the ProjectName repo".
    if owner.lower() == short.lower():
        try:
            login = gh.get_user().login
            alt = f"{login}/{short}"
            if alt.lower() != repo_name.lower():
                candidates.append(alt)
        except Exception:
            pass
    last_exc: Exception | None = None
    for cand in candidates:
        if cand in tried:
            continue
        tried.append(cand)
        try:
            r = gh.get_repo(cand)
            return r, r.full_name, tried
        except Exception as exc:
            last_exc = exc
            continue
    if owner.lower() == short.lower():
        want = short.lower()
        try:
            matches: list[Any] = []
            for i, rr in enumerate(_iter_user_affiliated_repos(gh)):
                if i >= 500:
                    break
                if (rr.name or "").lower() == want:
                    matches.append(rr)
            if len(matches) == 1:
                rr = matches[0]
                tried.append(f"affiliated_repos:{rr.full_name}")
                return rr, rr.full_name, tried
            if len(matches) > 1:
                names = [m.full_name for m in matches[:15]]
                raise RuntimeError(
                    f"Multiple repositories named '{short}' are visible to this token "
                    f"(personal and/or org): {names}. Pass an explicit `owner/{short}` or a github.com URL."
                ) from last_exc
        except RuntimeError:
            raise
        except Exception as exc:
            last_exc = last_exc or exc
    detail = str(last_exc) if last_exc else "not found"
    raise RuntimeError(f"GitHub get_repo failed ({detail}); tried {tried}") from last_exc


def _iter_user_affiliated_repos(gh: Any):
    """Repos the user owns, collaborates on, or has through an organization (GitHub ``/user/repos``)."""
    user = gh.get_user()
    try:
        return user.get_repos(affiliation="owner,collaborator,organization_member")
    except TypeError:
        return user.get_repos()


def _github_bfs_tree(repo_obj: Any, *, max_entries: int, max_depth: int) -> list[dict[str, str]]:
    """Breadth-first listing using the Contents API (no recursive git trees)."""
    rows: list[dict[str, str]] = []
    q: deque[tuple[str, int]] = deque([("", 0)])
    while q and len(rows) < max_entries:
        path, depth = q.popleft()
        try:
            node = repo_obj.get_contents(path or "")
        except Exception:
            continue
        items = node if isinstance(node, list) else [node]
        dirs: list[tuple[str, int]] = []
        for item in sorted(items, key=lambda c: (getattr(c, "type", "") != "dir", getattr(c, "path", "").lower())):
            if len(rows) >= max_entries:
                break
            typ = getattr(item, "type", "file") or "file"
            pth = getattr(item, "path", "") or ""
            rows.append({"path": pth, "type": typ})
            if typ == "dir" and depth + 1 < max_depth:
                dirs.append((pth, depth + 1))
        q.extend(dirs)
    return rows


def _mock_architecture_scan(repo: str) -> dict[str, Any]:
    outline = (
        f"[demo — set GITHUB_TOKEN for live data]\n\n"
        f"Mock architecture scan for `{repo}`:\n"
        "- Likely layout: README, src/ or packages/, tests/, infra or docker-compose\n"
        "- After configuring a PAT, this action returns the real README + file tree.\n"
    )
    return {"repo": repo, "outline": outline, "tree_entry_count": 0}


def _mock_my_repos() -> dict[str, Any]:
    return {
        "repos": [
            {
                "full_name": "octocat/Hello-World",
                "private": False,
                "description": "Demo repository",
                "html_url": "https://github.com/octocat/Hello-World",
                "default_branch": "master",
            },
            {
                "full_name": "hap/demo-app",
                "private": True,
                "description": "Stub repo for offline demos",
                "html_url": "https://github.com/hap/demo-app",
                "default_branch": "main",
            },
        ],
        "count": 2,
    }


def _mock_prs(repo: str) -> dict[str, Any]:
    return {
        "repo": repo,
        "prs": [
            {"number": 1284, "title": "fix: payment retry backoff",     "user": "alice", "state": "open"},
            {"number": 1283, "title": "feat: add metrics for orders",   "user": "bob",   "state": "open"},
            {"number": 1281, "title": "chore: bump deps",               "user": "carol", "state": "open"},
        ],
    }


def _mock_pr(repo: str, number: int) -> dict[str, Any]:
    return {
        "repo": repo,
        "number": number,
        "title": "fix: payment retry backoff",
        "body": "Increase exponential backoff base from 100ms to 200ms with jitter.",
        "files": [
            {"filename": "src/payments/retry.py", "additions": 12, "deletions": 4},
            {"filename": "tests/test_retry.py",  "additions": 18, "deletions": 0},
        ],
    }


def _mock_issues(repo: str) -> dict[str, Any]:
    return {
        "repo": repo,
        "issues": [
            {"number": 901, "title": "Flaky test: test_retry_jitter",  "user": "alice", "state": "open"},
            {"number": 902, "title": "Add OTel spans to memory writes", "user": "bob",  "state": "open"},
        ],
    }
