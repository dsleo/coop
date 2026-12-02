"""Regressions found by running every command against a real board."""

import json

import pytest
from typer.testing import CliRunner

from coop import auto, board, cli
from coop.board import BoardRepoEntry, CoopIssue
from coop.config import CoopConfig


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
