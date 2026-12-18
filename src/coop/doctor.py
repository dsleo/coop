"""Environment checks: tells a human or an AI agent exactly what is missing and how to fix it."""

from __future__ import annotations

import shutil
import subprocess
import sys
import os
import tempfile

from coop import __version__, sandbox
from coop.board import GhError, access_hint, current_github_user, list_registered_repos, missing_write_access, pending_invitations
from coop.config import detect_providers, load_config
from coop.runner import agent_login


def _c(name: str, ok: bool, detail: str, fix: str | None = None, required: bool = True) -> dict:
    return {"name": name, "ok": ok, "detail": detail, "fix": None if ok else fix, "required": required}


def _check_board_clone(board_repo: str) -> dict:
    """Exercise the same gh-to-git clone path used by a real Coop run."""
    fix = "Check Git and GitHub authentication; try `gh repo clone <board> <empty-directory> -- --depth=1` in a terminal."
    try:
        with tempfile.TemporaryDirectory(prefix="coop-doctor-") as temp_dir:
            env = os.environ.copy()
            env["GIT_TERMINAL_PROMPT"] = "0"
            proc = subprocess.run(
                ["gh", "repo", "clone", board_repo, f"{temp_dir}/board", "--", "--depth=1"],
                capture_output=True, text=True, timeout=30, env=env,
            )
        detail = "ok" if proc.returncode == 0 else (proc.stderr.strip() or "clone failed")[:500]
        return _c("board clone via gh", proc.returncode == 0, detail, fix)
    except (OSError, subprocess.TimeoutExpired) as e:
        return _c("board clone via gh", False, f"clone failed: {e}"[:500], fix)


def run_checks() -> list[dict]:
    checks = [_c("python>=3.11", sys.version_info >= (3, 11), sys.version.split()[0], "brew install python")]
    has_gh = shutil.which("gh") is not None
    checks.append(_c("gh installed", has_gh, shutil.which("gh") or "not found", "brew install gh"))
    authed = has_gh and subprocess.run(["gh", "auth", "status"], capture_output=True).returncode == 0
    checks.append(_c("gh logged in", authed, "ok" if authed else "not logged in", "gh auth login  (interactive: the USER must run this in a terminal)"))
    try:
        helper = subprocess.run(["git", "config", "--get-regexp", r"credential\..*helper"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        helper = ""
    checks.append(_c("git credential helper (for pushing)", bool(helper), helper.splitlines()[0].split()[-1] if helper else "none configured", "gh auth setup-git"))
    providers = detect_providers()
    checks.append(_c("an AI CLI (claude/codex/gemini)", bool(providers), ", ".join(providers) or "none on PATH", "install one and log in to your subscription, e.g. `npm i -g @anthropic-ai/claude-code` then `claude`"))
    cfg = load_config()
    for p in providers:  # on PATH is not enough: a half-installed npm package fails at spawn
        try:
            runs = subprocess.run([p, "--version"], capture_output=True, timeout=30).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            runs = False
        checks.append(_c(f"{p} runs", runs, "ok" if runs else f"`{p} --version` fails", f"reinstall {p} (e.g. `npm i -g` its package)", required=p == cfg.default_provider))
    if "claude" in providers:
        ok, who = agent_login("claude")
        checks.append(_c("claude logged in", ok, who, "run `claude` in a terminal and log in (the USER must do this)", required=cfg.default_provider == "claude"))
    checks.append(_c("coop configured", bool(cfg.board_repo), cfg.board_repo or "no board set", "coop init <owner>/coop-board  (ask the user for the board name)"))
    if cfg.board_repo and authed:
        try:
            n = len(list_registered_repos(cfg.board_repo))
            checks.append(_c("board reachable", True, f"{cfg.board_repo}: {n} registered repos"))
            checks.append(_check_board_clone(cfg.board_repo))
        except GhError as e:
            checks.append(_c("board reachable", False, str(e)[:200], "re-run `coop init <board>` (it accepts a pending invitation to that board); otherwise check the board name or ask the owner to `coop invite` you"))
        try:
            blocked = missing_write_access(cfg.board_repo, current_github_user())
            checks.append(_c("write access to board repos", not blocked, "all registered repos" if not blocked else "; ".join(access_hint(r, p) for r, p in blocked), "run the command above for each repo", required=False))
        except GhError:
            pass
        try:
            n = len(pending_invitations())
            checks.append(_c("pending invitations", True, f"{n} pending (list: `coop accept --list`)", required=False))
        except GhError:
            pass
    checks.append(_c("OS sandbox", sandbox.available(), "macOS sandbox-exec" if sandbox.available() else "not available: tool restrictions only", required=False) | {"ok": sandbox.available(), "fix": None})
    checks.append(_c(f"coop {__version__}", True, "installed"))
    return checks
