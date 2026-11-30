from coop.board import CoopIssue, board_readme


def test_readme_links_issues():
    out = board_readme("g/coop-board", [{"repo": "a/b", "default_budget": 50000}])
    assert "https://github.com/a/b/issues?q=is%3Aissue+is%3Aopen+label%3Acoop-help" in out and "50k" in out


def test_readme_issue_rows():
    mk = lambda n, labels, who: CoopIssue("a/b", n, f"t|{n}", f"https://github.com/a/b/issues/{n}", "", labels, who, "a", 50000)
    out = board_readme("g/x", [], [mk(2, ["coop-help", "coop-claimed", "size:small"], ["bob"]), mk(1, ["coop-help"], [])])
    assert out.index("#1]") < out.index("#2]")
    assert "t\\|1 | open | - | - | 50k |" in out
    assert "claimed | [@bob](https://github.com/bob) | small | 50k |" in out
