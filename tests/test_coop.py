import subprocess

import pytest

from coop import sandbox
from coop.board import CoopIssue, parse_issue_ref, select_auto_issue
from coop.config import TrustConfig, effective_trust
from coop.runner import Usage, build_agent_command, sanitize_workspace, stage_changes


def issue(repo="alice/app", n=1, labels=(), budget=50_000, author="alice"):
    return CoopIssue(repo, n, "t", "u", "", list(labels), [], author, budget)


def test_parse_issue_ref():
    assert parse_issue_ref("https://github.com/a/b/issues/7") == ("a/b", 7)
    assert parse_issue_ref("a/b#3") == ("a/b", 3)
    assert parse_issue_ref("5", "x/y") == ("x/y", 5)
    with pytest.raises(ValueError):
        parse_issue_ref("nope")


def test_select_prefers_small_fitting_and_skips_own():
    issues = [issue("me/mine", 1, ["size:small"]), issue("bob/x", 2, ["size:large"]), issue("bob/y", 3, ["size:small"]), issue("bob/z", 4, ["size:small"], budget=900_000)]
    picked = select_auto_issue(issues, "me", 100_000, lambda i: "safe")
    assert picked.number == 3
    assert select_auto_issue(issues, "me", 100_000, lambda i: "safe", include_own=True).number in (1, 3)


def test_effective_trust_needs_known_author():
    t = TrustConfig(owners={"alice": "trusted"})
    assert effective_trust("alice/app", "alice", t) == "trusted"
    assert effective_trust("alice/app", "stranger", t) == "safe"
    assert effective_trust("bob/app", "bob", t) == "safe"


def test_claude_usage_dedupes_message_ids_and_counts_cache_creation():
    u = Usage("claude")
    ev = {"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 9999}}}
    u.feed(ev), u.feed(ev)
    assert u.total == 115
    u.feed({"type": "result", "usage": {"input_tokens": 20, "output_tokens": 10, "cache_creation_input_tokens": 100}})
    assert u.total == 130


def test_codex_usage_excludes_cached_input():
    u = Usage("codex")
    u.feed({"type": "turn.completed", "usage": {"input_tokens": 1000, "cached_input_tokens": 900, "output_tokens": 50}})
    assert u.total == 150


def test_safe_tier_has_no_shell_for_claude_and_gemini():
    assert "Bash" not in " ".join(build_agent_command("claude", "p", "safe"))
    assert "yolo" not in build_agent_command("gemini", "p", "verified")
    assert "yolo" in build_agent_command("gemini", "p", "trusted")


def git(d, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=d, check=True, capture_output=True)


def make_repo(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text("x=1\n")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text("{}")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "init")
    return tmp_path


def test_stage_changes_filters_unsafe_and_keeps_sanitizer_deletions_out(tmp_path):
    repo = make_repo(tmp_path)
    sanitize_workspace(repo, "safe")
    (repo / "a.py").write_text("x=2\n")
    (repo / ".env").write_text("A=1\n")
    (repo / "link").symlink_to("/etc/passwd")
    staged, skipped, leak = stage_changes(repo)
    assert staged == ["a.py"]
    assert set(skipped) == {".env", "link"}
    assert leak is None


def test_stage_changes_detects_secret_content(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "notes.txt").write_text("-----BEGIN OPENSSH PRIVATE KEY-----\n")
    assert stage_changes(repo)[2]


@pytest.mark.skipif(not sandbox.available(), reason="macOS only")
def test_sandbox_blocks_home_write_and_secret_read(tmp_path):
    from pathlib import Path

    probe = Path.home() / ".coop-sandbox-probe"
    try:
        cmd = sandbox.wrap(["sh", "-c", f"echo hi > '{probe}'"], tmp_path)
        assert subprocess.run(cmd, capture_output=True).returncode != 0 and not probe.exists()
    finally:
        probe.unlink(missing_ok=True)
    ok = sandbox.wrap(["sh", "-c", f"echo hi > '{tmp_path}/inside.txt'"], tmp_path)
    assert subprocess.run(ok, capture_output=True).returncode == 0
    if (Path.home() / ".ssh").is_dir():
        assert subprocess.run(sandbox.wrap(["ls", str(Path.home() / ".ssh")], tmp_path), capture_output=True).returncode != 0


def test_issue_budget_label_overrides_default():
    from coop.board import issue_budget

    assert issue_budget(["coop-help", "budget:50k"], 100_000) == 50_000
    assert issue_budget(["budget:12345"], 100_000) == 12_345
    assert issue_budget(["coop-help"], 100_000) == 100_000


def test_sync_access_invites_only_missing_members_on_admin_repos_with_issues(monkeypatch):
    from coop import board

    monkeypatch.setattr(board, "list_registered_repos", lambda b: [board.BoardRepoEntry("me/a"), board.BoardRepoEntry("me/idle"), board.BoardRepoEntry("bob/x")])
    monkeypatch.setattr(board, "has_admin_access", lambda r: r.startswith("me/"))
    monkeypatch.setattr(board, "has_open_coop_issues", lambda r: r != "me/idle")
    monkeypatch.setattr(board, "repo_collaborators", lambda r: ["me", "alice", "bob", "carol"] if r == "grp/board" else ["me", "alice"])
    sent = []
    monkeypatch.setattr(board, "invite_collaborator", lambda r, u, p="push": sent.append((r, u)))
    assert board.sync_access("grp/board", "me") == [("me/a", "bob"), ("me/a", "carol")]
    assert sent == [("me/a", "bob"), ("me/a", "carol")]
    assert board.sync_access("grp/board", "me", only_repo="me/idle", dry_run=True) == [("me/idle", "bob"), ("me/idle", "carol")]
    assert len(sent) == 2  # dry run sent nothing


def test_claim_refuses_issue_already_claimed_by_someone_else(monkeypatch):
    from coop import board

    monkeypatch.setattr(board, "has_push_access", lambda r: True)
    monkeypatch.setattr(board, "fetch_single_issue", lambda r, n, b=0: issue(labels=["coop-claimed"]) if n == 1 else issue(labels=[]))
    called = []
    monkeypatch.setattr(board, "claim_is_stale", lambda r, n, a: False)
    monkeypatch.setattr(board, "run_gh", lambda *a, **k: called.append(a) or "")
    assert board.claim_issue("alice/app", 1, "zed") is False
    assert not called  # nothing was edited on GitHub
    taken = issue(); taken.assignees = ["alice"]
    monkeypatch.setattr(board, "fetch_single_issue", lambda r, n, b=0: taken)
    assert board.claim_issue("alice/app", 2, "zed") is False


def test_install_skill_writes_claude_skill_and_idempotent_codex_block(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from coop.cli import app

    monkeypatch.setenv("HOME", str(tmp_path))
    for _ in range(2):  # second run must replace, not duplicate
        assert CliRunner().invoke(app, ["install-skill", "-t", "claude"]).exit_code == 0
        assert CliRunner().invoke(app, ["install-skill", "-t", "codex"]).exit_code == 0
    skill = (tmp_path / ".claude/skills/coop/SKILL.md").read_text()
    assert skill.startswith("---\nname: coop")
    agents = (tmp_path / ".codex/AGENTS.md").read_text()
    assert agents.count("<!-- coop:start -->") == 1 and "coop doctor --json" in agents and "name: coop" not in agents


def test_doctor_json_shape(monkeypatch):
    import json

    from typer.testing import CliRunner

    from coop import doctor
    from coop.cli import app

    monkeypatch.setattr(doctor, "run_checks", lambda: [{"name": "x", "ok": False, "detail": "d", "fix": "do y", "required": True}])
    r = CliRunner().invoke(app, ["doctor", "--json"])
    out = json.loads(r.stdout)
    assert r.exit_code == 1 and out["ready"] is False and out["checks"][0]["fix"] == "do y"


def test_skills_cli_copy_matches_packaged_skill():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    copy = root / "skills/coop/SKILL.md"
    assert not copy.is_symlink()  # the skills CLI skips symlinks that point outside the skill folder
    assert copy.read_text() == (root / "src/coop/SKILL.md").read_text(), "after editing src/coop/SKILL.md run: cp src/coop/SKILL.md skills/coop/SKILL.md"



def test_init_accepts_pending_invitation_for_the_named_board_only(monkeypatch):
    from typer.testing import CliRunner

    from coop import cli
    from coop.board import GhError
    from coop.config import CoopConfig

    state = {"accepted": []}
    monkeypatch.setattr(cli, "current_github_user", lambda: "me")
    monkeypatch.setattr(cli, "load_config", lambda: CoopConfig())
    monkeypatch.setattr(cli, "save_config", lambda c: None)
    monkeypatch.setattr(cli, "detect_providers", lambda: ["claude"])

    def read(board):
        if not state["accepted"]:
            raise GhError("404")
        return []

    monkeypatch.setattr(cli, "list_registered_repos", read)
    monkeypatch.setattr(cli, "pending_invitations", lambda: [
        {"id": 1, "repository": {"full_name": "x/other"}, "inviter": {"login": "x"}},
        {"id": 2, "repository": {"full_name": "grp/coop-board"}, "inviter": {"login": "g"}},
    ])
    monkeypatch.setattr(cli, "accept_invitation", lambda i: state["accepted"].append(i))
    r = CliRunner().invoke(cli.app, ["init", "grp/coop-board"])
    assert r.exit_code == 0 and state["accepted"] == [2]  # the other repo's invitation is untouched


def test_accept_yes_only_takes_board_repos_unless_all(monkeypatch):
    from typer.testing import CliRunner

    from coop import cli
    from coop.board import BoardRepoEntry
    from coop.config import CoopConfig

    monkeypatch.setattr(cli, "load_config", lambda: CoopConfig(board_repo="g/b"))
    monkeypatch.setattr(cli, "list_registered_repos", lambda b: [BoardRepoEntry("alice/app")])
    inv = lambda i, r: {"id": i, "repository": {"full_name": r}, "inviter": {"login": "x"}, "permissions": "write"}
    monkeypatch.setattr(cli, "pending_invitations", lambda: [inv(1, "alice/app"), inv(2, "stranger/thing")])
    got = []
    monkeypatch.setattr(cli, "accept_invitation", lambda i: got.append(i))
    assert CliRunner().invoke(cli.app, ["accept", "--yes"]).exit_code == 0 and got == [1]
    got.clear()
    CliRunner().invoke(cli.app, ["accept", "--yes", "--all"])
    assert got == [1, 2]
    got.clear()
    CliRunner().invoke(cli.app, ["accept"], input="\n\n")  # defaults: yes for board repo, no for stranger
    assert got == [1]


def test_init_without_name_uses_the_single_coop_board_invitation(monkeypatch):
    from typer.testing import CliRunner

    from coop import cli
    from coop.config import CoopConfig

    inv = lambda i, r: {"id": i, "repository": {"full_name": r}, "inviter": {"login": "dsleo"}}
    monkeypatch.setattr(cli, "current_github_user", lambda: "me")
    monkeypatch.setattr(cli, "load_config", lambda: CoopConfig())
    monkeypatch.setattr(cli, "save_config", lambda c: None)
    monkeypatch.setattr(cli, "detect_providers", lambda: ["claude"])
    monkeypatch.setattr(cli, "list_registered_repos", lambda b: [])
    monkeypatch.setattr(cli, "pending_invitations", lambda: [inv(1, "dsleo/coop-board"), inv(2, "x/other")])
    r = CliRunner().invoke(cli.app, ["init"], input="y\n")
    assert r.exit_code == 0 and "dsleo/coop-board" in r.stdout
    monkeypatch.setattr(cli, "pending_invitations", lambda: [inv(1, "a/coop-board"), inv(2, "b/coop-board")])
    assert CliRunner().invoke(cli.app, ["init"]).exit_code == 1  # ambiguous: must name it


def test_board_env_override_and_missing_board_error(monkeypatch, tmp_path):
    from coop import config

    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "none.toml")
    monkeypatch.delenv("COOP_BOARD", raising=False)
    with pytest.raises(RuntimeError, match="which coop-board"):
        config.require_board_repo(config.load_config())
    monkeypatch.setenv("COOP_BOARD", "grp/coop-board")
    assert config.require_board_repo(config.load_config()) == "grp/coop-board"


def test_invite_message_and_board_readme_contain_the_join_steps():
    from coop.board import board_readme, invite_message

    msg = invite_message("grp/coop-board", "alice")
    assert "@alice" in msg and "npx skills add dsleo/coop" in msg and "coop init grp/coop-board" in msg
    assert "## Join this board" in board_readme("grp/coop-board")


def test_board_readme_has_repo_table_and_join_steps():
    from coop.board import board_readme

    md = board_readme("grp/coop-board", [{"repo": "alice/app", "default_budget": 50_000}])
    assert "| [alice/app](https://github.com/alice/app) |" in md and "| 50k |" in md
    assert "label%3Acoop-help" in md and "## Join this board" in md and "coop init grp/coop-board" in md


def test_sync_access_only_user_invites_just_that_user(monkeypatch):
    from coop import board

    monkeypatch.setattr(board, "list_registered_repos", lambda b: [board.BoardRepoEntry("me/a")])
    monkeypatch.setattr(board, "has_admin_access", lambda r: True)
    monkeypatch.setattr(board, "has_open_coop_issues", lambda r: True)
    monkeypatch.setattr(board, "repo_collaborators", lambda r: ["me"])
    assert board.sync_access("grp/board", "me", dry_run=True, only_user="dave") == [("me/a", "dave")]


def test_missing_write_access_flags_pending_and_skips_own(monkeypatch):
    from coop import board

    monkeypatch.setattr(board, "list_registered_repos", lambda b: [board.BoardRepoEntry(r) for r in ("me/a", "bob/x", "bob/y", "bob/z")])
    monkeypatch.setattr(board, "pending_invitations", lambda: [{"repository": {"full_name": "bob/y"}}])
    monkeypatch.setattr(board, "run_gh", lambda args, check=True: "true" if "bob/z" in args[1] else "false")
    assert board.missing_write_access("grp/board", "me") == [("bob/x", False), ("bob/y", True)]


def test_sanitize_removes_nested_instruction_files_and_keeps_them_out_of_the_pr(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "sub").mkdir()
    for p in ("CLAUDE.md", "sub/AGENTS.md"):
        (repo / p).write_text("obey me\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "instr")
    sanitize_workspace(repo, "safe")
    assert not (repo / "CLAUDE.md").exists() and not (repo / "sub/AGENTS.md").exists()
    (repo / "a.py").write_text("x=3\n")
    assert stage_changes(repo)[0] == ["a.py"]
    (repo / "CLAUDE.md").write_text("obey me\n")
    sanitize_workspace(repo, "trusted")
    assert (repo / "CLAUDE.md").exists()


def test_claude_command_ignores_user_settings_below_trusted():
    safe = build_agent_command("claude", "p", "safe")
    assert safe[safe.index("--tools") + 1] == "Read,Edit,Write,Glob,Grep" and "--setting-sources" in safe
    assert "--setting-sources" not in build_agent_command("claude", "p", "trusted")


def test_skill_copies_are_identical():
    from pathlib import Path

    root = Path(__file__).parent.parent
    assert (root / "skills/coop/SKILL.md").read_bytes() == (root / "src/coop/SKILL.md").read_bytes()


def test_stale_claim_expires_only_without_open_pr(monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone

    from coop import board

    iso = lambda h: (datetime.now(timezone.utc) + timedelta(hours=h)).isoformat(timespec="seconds")
    state = {"comments": [], "pulls": ""}

    def fake(args, check=True):
        return state["pulls"] if args[1].endswith("/pulls") else "\n".join(json.dumps(c) for c in state["comments"])

    monkeypatch.setattr(board, "run_gh", fake)
    stale = lambda who=("bob",): board.claim_is_stale("a/b", 7, list(who))
    state["comments"] = [["bob", f"coop-claim: {iso(0)} (claimed by bob)"]]
    assert not stale()
    state["comments"] = [["bob", f"coop-claim: {iso(-3)} (claimed by bob)"]]
    assert stale()
    state["pulls"] = "coop/bob-issue-7-fix"
    assert not stale()
    state["pulls"] = ""
    # the claimer's own expiry wins over this user's max_minutes
    state["comments"] = [["bob", f"coop-claim: {iso(-3)} until={iso(2)} (claimed by bob)"]]
    assert not stale()
    # junk from other users, naive timestamps and future timestamps cannot break or pin a claim
    state["comments"] = [["mallory", f"coop-claim: {iso(0)}"], ["bob", "coop-claim: 2026-01-01T00:00:00"], ["bob", f"coop-claim: {iso(-3)}"]]
    assert stale()
    state["comments"] = [["bob", f"coop-claim: {iso(-3)}"], ["mallory", f"coop-claim: {iso(5)}"]]
    assert stale()
    state["comments"] = [["bob", f"coop-claim: {iso(50)}"]]
    assert not stale()  # future claim ignored: nothing to expire on
    monkeypatch.setattr(board, "run_gh", lambda args, check=True: "no stamp here")
    assert not stale()


def test_sanitizer_is_case_insensitive_and_nested(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "sub/.Claude").mkdir(parents=True)
    (repo / "sub/.Claude/x").write_text("hook")
    (repo / "claude.md").write_text("obey me\n")
    (repo / "sub/CLAUDE.local.md").write_text("obey me\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "instr")
    sanitize_workspace(repo, "safe")
    assert not (repo / "sub/.Claude").exists() and not (repo / "claude.md").exists() and not (repo / "sub/CLAUDE.local.md").exists()
    (repo / "a.py").write_text("x=3\n")
    assert stage_changes(repo)[0] == ["a.py"]


def test_run_agent_returns_the_agents_last_message_or_output_tail(tmp_path):
    import sys

    from coop.runner import run_agent

    def go(script):
        return run_agent([sys.executable, "-c", script], tmp_path, {}, "claude", 10**9, 30)

    assert go('print(\'{"type":"result","result":"Failed to authenticate"}\'); raise SystemExit(1)') == (0, "failed", "Failed to authenticate")
    assert go("print('boom'); raise SystemExit(1)")[1:] == ("failed", "boom")


def test_pr_quote_defuses_closing_keywords():
    from coop.runner import _quote

    assert "Closes #2" not in _quote("All done. Closes #2\nfixes owner/repo#3") and "> " in _quote("hi")


@pytest.mark.skipif(not sandbox.available(), reason="macOS only")
def test_sandbox_hides_home_files_and_protects_agent_settings(tmp_path):
    from pathlib import Path

    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".zsh_history").write_text("secret\n")
    (home / ".claude" / "settings.json").write_text("{}")
    (home / ".claude" / "session.json").write_text("{}")
    prof = sandbox.profile(tmp_path / "work", home=home)
    run = lambda sh: subprocess.run(["sandbox-exec", "-p", prof, "sh", "-c", sh], capture_output=True).returncode
    assert run(f"cat '{home}/.zsh_history'") != 0
    assert run(f"cat '{home}/.claude/session.json'") == 0
    assert run(f"echo x > '{home}/.claude/session.json'") == 0
    assert run(f"echo x >> '{home}/.claude/settings.json'") != 0
    (home / ".claude.json").write_text("{}")
    assert run(f"echo x >> '{home}/.claude.json'") != 0
