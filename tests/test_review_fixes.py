"""Regressions found by running every command against a real board."""

import json
import os
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from coop import auto, board, cli
from coop.board import BoardRepoEntry, CoopIssue
from coop.config import CoopConfig


@pytest.mark.skipif(os.name == "nt", reason="process group signals require POSIX")
def test_agent_timeout_kills_process_that_ignores_sigterm(tmp_path):
    # Run the regression in a subprocess so a broken timeout cannot hang pytest.
    code = """
import signal, sys
from pathlib import Path
from coop.runner import run_agent
script = 'import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print("ready", flush=True); time.sleep(60)'
_, status, _ = run_agent([sys.executable, '-c', script], Path.cwd(), {}, 'claude', 1000000, 1)
assert status == 'timeout', status
"""
    result = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=12)
    assert result.returncode == 0, result.stderr


def test_failed_clone_removes_temporary_worktree(monkeypatch, tmp_path):
    from coop import runner

    root = tmp_path / "coop-worktree"
    root.mkdir()
    monkeypatch.setattr(runner.tempfile, "mkdtemp", lambda **kwargs: str(root))

    def fail_clone(*args, **kwargs):
        raise RuntimeError("clone failed")

    monkeypatch.setattr(runner, "run_gh", fail_clone)
    with pytest.raises(RuntimeError, match="clone failed"):
        runner.prepare_worktree("alice/app", 1, "bob")
    assert not root.exists()


def test_doctor_checks_gh_clone_and_reports_failure(monkeypatch):
    from coop import doctor

    calls = []

    def failed_clone(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 1, "", "git cannot start")

    monkeypatch.setattr(doctor.subprocess, "run", failed_clone)
    result = doctor._check_board_clone("alice/board")
    assert calls[0][0][:4] == ["gh", "repo", "clone", "alice/board"]
    assert calls[0][1]["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert not result["ok"] and result["required"]
    assert result["detail"] == "git cannot start"


def test_doctor_reports_clone_timeout(monkeypatch):
    from coop import doctor

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("gh", 30)

    monkeypatch.setattr(doctor.subprocess, "run", timeout)
    result = doctor._check_board_clone("alice/board")
    assert not result["ok"] and "timed out" in result["detail"]


def _issue(n=1, url="u1"):
    return CoopIssue("alice/app", n, "t", url, "", ["coop-help"], [], "alice", 50_000)


def test_repos_command_runs(monkeypatch):
    monkeypatch.setattr(cli, "require_board_repo", lambda cfg: "grp/board")
    monkeypatch.setattr(cli, "list_registered_repos", lambda b: [BoardRepoEntry("alice/app")])
    r = CliRunner().invoke(cli.app, ["repos"])
    assert r.exit_code == 0, r.output  # used to raise NameError: blocked


def test_no_claim_run_never_releases_someone_elses_claim(monkeypatch):
    released = []
    monkeypatch.setattr(auto, "release_issue", lambda *a: released.append(a))
    monkeypatch.setattr(auto, "execute_coop_run", lambda *a: type("R", (), {"pr_url": None})())
    auto.claim_and_run(_issue(), CoopConfig(), "claude", 1000, "safe", "me", claim=False)
    assert released == []
    auto.claim_and_run(_issue(), CoopConfig(), "claude", 1000, "safe", "me", claim=False, already_claimed=True)
    assert len(released) == 1  # auto mode claimed it itself, so it gives it back


def test_auto_skips_issues_already_tried(monkeypatch):
    monkeypatch.setattr(auto, "require_agent_login", lambda p: "x")
    monkeypatch.setattr(auto, "current_github_user", lambda: "me")
    monkeypatch.setattr(auto, "load_trust", lambda: None)
    monkeypatch.setattr(auto, "effective_trust", lambda *a: "safe")
    monkeypatch.setattr(auto, "fetch_open_coop_issues", lambda b: [_issue(1, "u1")])
    monkeypatch.setattr(auto, "claim_issue", lambda *a: True)
    monkeypatch.setattr(auto, "claim_and_run", lambda *a, **k: "ran")
    cfg = CoopConfig(board_repo="grp/board")
    assert auto.run_auto_once(cfg, "claude", 50_000)[1] == "ran"
    assert auto.run_auto_once(cfg, "claude", 50_000, skip={"u1"}) is None


def test_json_errors_are_json(monkeypatch, capsys):
    def boom(*a, **k):
        raise board.GhError("no board")

    monkeypatch.setattr(cli, "run_auto_once", boom)
    monkeypatch.setattr("sys.argv", ["coop", "auto", "--json"])
    with pytest.raises(SystemExit):
        cli.main()
    cli.console.quiet = False
    assert json.loads(capsys.readouterr().out) == {"status": "error", "error": "no board"}


def test_flag_rejects_unknown_size(monkeypatch):
    monkeypatch.setattr(board, "run_gh", lambda *a, **k: pytest.fail("must not touch GitHub"))
    with pytest.raises(ValueError):
        board.flag_issue("alice/app", 1, size="huge")
