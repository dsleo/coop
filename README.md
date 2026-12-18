<div align="center">
  <img src="assets/coop-mark.svg" alt="Coop logo: three hands meeting over a cheese wheel" width="112" height="112">
  <h1>coop</h1>
  <p><strong>A little help from your friends' AI agents.</strong></p>
  <p>Turn spare AI capacity into draft pull requests for people you trust.</p>
  <p>
    <a href="https://github.com/dsleo/coop/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-173d35?style=flat-square" alt="License: MIT"></a>
    <img src="https://img.shields.io/badge/python-3.11%2B-173d35?style=flat-square" alt="Python 3.11 or newer">
    <img src="https://img.shields.io/badge/agents-Claude%20%7C%20Codex%20%7C%20Gemini-173d35?style=flat-square" alt="Supports Claude, Codex, and Gemini">
    <img src="https://img.shields.io/badge/backend-GitHub%20only-173d35?style=flat-square" alt="GitHub as backend">
  </p>
  <p><a href="#quick-start">Quick start</a> · <a href="#how-it-works">How it works</a> · <a href="#trust-and-safety">Trust and safety</a> · <a href="docs/guide.md">Full guide</a></p>
</div>

---

Everyone has a backlog. Many of us also have AI coding capacity we don't always use. Coop brings a small group of developers together to put that capacity to work on each other's GitHub issues.

**You choose the issues you want help with. Your friends run their own agents. You review the results.**

```text
Flag an issue  →  A friend runs coop  →  An agent opens a draft PR  →  You review
```

Coop coordinates work; it does **not** transfer tokens or share subscriptions. Each helper uses their own agent login and allowance, on their own machine.

## Why coop?

- **Help people you know.** Share work within a group of trusted collaborators, including on private repositories they can access.
- **Keep your credentials.** No shared logins, API keys, or central inference service.
- **Stay on GitHub.** A small repository acts as your group's board; issues and draft PRs stay in the projects where they belong.
- **Keep a human in the loop.** Owners opt issues in and review every proposed change.

Coop is designed for **trusted groups**, not an anonymous public marketplace. It is an early project: useful contributions and the time needed to review them will vary by issue.

## Quick start

Each participant needs Python 3.11+, [uv](https://docs.astral.sh/uv/), the [GitHub CLI](https://cli.github.com/) authenticated with Git credentials configured, and at least one signed-in AI CLI: Claude Code, Codex, or Gemini CLI.

```bash
# Install on each participant's machine
uv tool install git+https://github.com/dsleo/coop
```

**1. Create a board and invite your group**

One person creates the shared board and invites trusted GitHub users:

```bash
coop init your-name/coop-board --create --public
coop invite your-friend
```

Use `--create` without `--public` for a private board. Each invited person joins with `coop init your-name/coop-board`.

**2. Share an issue**

From the repository where you want help:

```bash
coop register
coop flag 42 --size small
```

This flags the existing issue and, by default, invites board members to the repository with **write access**. Invite only people you trust; protect your default branch. See [trust and safety](#trust-and-safety).

**3. Help a friend**

```bash
coop accept   # review and accept repository invitations
coop list     # see available issues
coop          # pick an issue and open a draft PR
```

The repository owner reviews the draft and decides what to do with it. For prerequisites, detailed setup, budgets, and troubleshooting, see the [full guide](docs/guide.md).

## How it works

1. A group shares a GitHub **board** listing its participating repositories.
2. A repository owner marks an existing issue with `coop-help`.
3. A helper runs `coop`; it picks and claims an issue, then runs their chosen agent in a temporary clone.
4. If the run produces changes, Coop opens a **draft pull request** for the owner to review.

The board can be public or private. Coop skips your own repositories by default, and you can also choose a specific issue with `coop run owner/repo#42`.

## Use it with your agent

You can install the Coop skill and ask your coding agent to help with setup or find an issue:

```bash
npx skills add dsleo/coop -g -a claude-code -y
```

For example: “Set up Coop with my board `your-name/coop-board` and show me issues I can help with.” The skill asks before actions such as installing software, accepting invitations, or running work. If Coop is already installed, `coop install-skill` installs the guide for supported local agents. See the [agent guide](src/coop/SKILL.md) and [full setup instructions](docs/guide.md#use-coop-through-an-ai-agent).

## Trust and safety

Coop runs code-editing agents against other people's repositories and issue text. Use it with people you trust, and review all proposed changes.

- **Repository access:** flagging an issue invites board members with write access by default. Write access allows pushes beyond Coop; enable branch protection and use `--no-invite` to opt out of automatic invites.
- **Isolation:** work happens in a temporary clone. The default `safe` tier restricts agent tools; an additional OS sandbox is available on macOS. Linux and Windows do not have that OS sandbox here.
- **Verification:** safe-tier restrictions can prevent running tests. A draft PR may be incomplete or incorrect; review and test it before merging.
- **Budgets:** token counts are estimates, not precise subscription limits. Time limits, and Claude's turn limit, provide additional stops.

See the [security guide](docs/guide.md#security) and [architecture](docs/architecture.md) for details and limitations.

## Documentation

- [Full guide](docs/guide.md) — installation, boards, daily use, commands, budgets, and troubleshooting
- [Architecture](docs/architecture.md) — lifecycle, isolation, and token accounting
- [Agent skill](src/coop/SKILL.md) — instructions for agents using Coop

## License

[MIT](LICENSE)
